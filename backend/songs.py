"""Song projects: one uploaded song per project, and its beats (docs/SONG_MODE.md).

The song file follows the clip lifecycle (staging, validated, ready). Its beats are an analysis
operation on the shared color-analysis lifecycle, bound to the song's SHA-256.
"""

import hashlib
import json
import logging
import re
import sys
import uuid
from functools import partial
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

import beats
import clips
import color_analysis as color
import pacing_analysis
import projects
import reference_engine as engine
from references import ReferenceError

logger = logging.getLogger(__name__)
ALGORITHM = "song-beats-v1"
TABLE = "song_operations"
STAGING = "song-staging"
TOTAL_SECONDS = 120
MAX_SECONDS = 600  # A song may run past the 120 s output; only its first 120 s are used.
# Upload extension -> the FFprobe format name its container must report.
FORMATS = {".mp3": "mp3", ".wav": "wav", ".m4a": "mov", ".aac": "aac"}
UNSUPPORTED = "Choose an MP3, WAV, M4A or AAC audio file."
Sha256 = Field(pattern=r"^[0-9a-f]{64}$")


class SongDetails(color.Schema):
    filename: str
    size_bytes: int = Field(gt=0)
    duration_seconds: float = Field(gt=0, le=MAX_SECONDS, allow_inf_nan=False)
    audio_codec: str


class Song(SongDetails):
    sha256: str = Sha256
    saved_at: str


class Result(color.Schema):
    status: Literal["empty", "ready", "unavailable"]
    song: Song | None = None


class Identity(color.Schema):
    media_sha256: str = Sha256


class Features(color.Schema):
    """Per beat: the kick's onset peak (finds downbeats) and the loudness in dB over +-2 s."""

    accent: list[float] = Field(max_length=beats.MAX_BEATS)
    energy: list[float] = Field(max_length=beats.MAX_BEATS)


class Blueprint(color.Schema):
    schema_version: Literal[1] = 1
    algorithm_version: Literal["song-beats-v1"] = ALGORITHM
    analyzed_at: str
    source: Identity
    analyzed_seconds: float = Field(gt=0, le=120.1, allow_inf_nan=False)
    rhythm: beats.Rhythm
    # Absent in beats found before cutting styles; "Find the beats" then runs again.
    features: Features | None = None

    @model_validator(mode="after")
    def aligned(self):
        count = len(self.rhythm.beats)
        if self.features and {len(self.features.accent), len(self.features.energy)} != {count}:
            raise ValueError("Beat features must match the beats.")
        return self


class Operation(color.Operation):
    blueprint: Blueprint | None = None


class Binding(color.Schema):
    """The beats a sequence was cut to."""

    source: Identity
    operation_id: uuid.UUID
    algorithm_version: Literal["song-beats-v1"]
    analyzed_at: str


def validate_type(file):
    basename = (file.filename or "").replace("\\", "/").split("/")[-1]
    extension = Path(basename).suffix.lower()
    safe = re.sub(r"[^\w. -]", "_", basename, flags=re.UNICODE)[-120:].strip(" .")
    if extension not in FORMATS or not safe or safe.lower() == extension[1:]:
        raise ReferenceError(415, "unsupported_media", UNSUPPORTED)
    content = (file.content_type or "").lower()
    if not content.startswith("audio/") and content not in {"application/octet-stream", ""}:
        raise ReferenceError(415, "unsupported_media", UNSUPPORTED)
    return safe, extension


def parse(raw, extension, filename, size):
    try:
        data = json.loads(raw)
        container, streams = data["format"], data["streams"]
        formats = str(container.get("format_name", "")).split(",")
    except (ValueError, UnicodeDecodeError, TypeError, KeyError, AttributeError):
        raise ReferenceError(422, "invalid_metadata", "The audio metadata is invalid.") from None
    if FORMATS[extension] not in formats:
        raise ReferenceError(415, "unsupported_media", "The file does not match its extension.")
    duration = clips._positive_number(container.get("duration"))
    if duration > MAX_SECONDS:
        raise ReferenceError(422, "duration_limit", "Songs must be 10 minutes or shorter.")
    audios = [s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"]
    if not audios:
        raise ReferenceError(415, "unsupported_media", "The file must contain an audio stream.")
    codec = audios[0].get("codec_name")
    if not isinstance(codec, str) or not re.fullmatch(r"[a-zA-Z0-9_]{1,40}", codec):
        raise ReferenceError(422, "invalid_metadata", "The audio metadata is invalid.")
    return SongDetails(
        filename=filename, size_bytes=size, duration_seconds=duration, audio_codec=codec
    )


# The shared probe words its failures for videos; a song upload names audio instead.
PROBE_MESSAGES = {
    "unsupported_media": "The file is not readable audio.",
    "invalid_metadata": "The audio metadata is invalid.",
    "inspector_unavailable": "Audio inspection is unavailable on this server.",
}


async def probe(path, extension, filename, size):
    try:
        return await clips.probe_file(path, extension, filename, size, parse)
    except ReferenceError as exc:
        if "video" in exc.message.lower() and exc.code in PROBE_MESSAGES:
            raise ReferenceError(exc.status_code, exc.code, PROBE_MESSAGES[exc.code]) from None
        raise


def row(connection, project_id):
    project = projects.row_project(connection, project_id)
    song = connection.execute("SELECT * FROM songs WHERE project_id=?", (project_id,)).fetchone()
    return project, song


def read(project_id):
    projects.identifier(project_id)
    with projects.database() as connection:
        _, song = row(connection, project_id)
    if not song or song["state"] != "ready":
        return Result(status="unavailable" if song else "empty")
    details = Song(**json.loads(song["metadata"]), sha256=song["sha256"], saved_at=song["saved_at"])
    path = projects.media_path(project_id, song["filename"])
    if not path.is_file() or path.stat().st_size != details.size_bytes:
        return Result(status="unavailable")
    return Result(status="ready", song=details)


def begin(project_id):
    """Check the project takes a song. Returns the current song's filename when replacing it."""
    with projects.database() as connection:
        project, song = row(connection, project_id)
        if project["status"] != "active":
            raise ReferenceError(409, "project_deleting", "Retry deleting this project first.")
        if project["kind"] != "song":
            raise ReferenceError(409, "reference_project", "Only song projects take a song.")
        if song:
            # Replacing: the current song stays until the new one is validated and in place.
            return song["filename"] or ""
        connection.execute(
            "INSERT INTO songs(project_id, state) VALUES (?, 'staging')", (project_id,)
        )
    return None


def replace(project_id, path, details, digest, old):
    """Move the validated new song in, point the row at it, then delete the old file."""
    destination = projects.media_path(project_id, path.name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # shortcut: a crash between this move and the row update leaves an unreferenced file in the
    # project folder until the project is deleted; add a sweep if that ever matters.
    path.replace(destination)
    try:
        with projects.database() as connection:
            connection.execute(
                "UPDATE songs SET state='ready', filename=?, metadata=?, sha256=?, saved_at=? "
                "WHERE project_id=?",
                (path.name, details.model_dump_json(), digest, projects.now(), project_id),
            )
            connection.execute(
                "UPDATE projects SET updated_at=? WHERE id=?", (projects.now(), project_id)
            )
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    if old and old != path.name:
        projects.media_path(project_id, old).unlink(missing_ok=True)


def retain(project_id, path, details, digest, old=None):
    if old is not None:
        return replace(project_id, path, details, digest, old)
    destination = projects.media_path(project_id, path.name)
    with projects.database() as connection:
        connection.execute(
            "UPDATE songs SET state='validated', filename=?, metadata=?, sha256=?, saved_at=? "
            "WHERE project_id=?",
            (path.name, details.model_dump_json(), digest, projects.now(), project_id),
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    path.replace(destination)
    with projects.database() as connection:
        connection.execute("UPDATE songs SET state='ready' WHERE project_id=?", (project_id,))
        connection.execute(
            "UPDATE projects SET updated_at=? WHERE id=?", (projects.now(), project_id)
        )


def abort(project_id):
    with projects.database() as connection:
        song = connection.execute(
            "SELECT * FROM songs WHERE project_id=?", (project_id,)
        ).fetchone()
        if not song or song["state"] == "ready":
            return
        if song["filename"]:
            projects.media_path(project_id, song["filename"]).unlink(missing_ok=True)
        connection.execute("DELETE FROM songs WHERE project_id=?", (project_id,))


def remove(project_id):
    projects.identifier(project_id)
    with projects.database() as connection:
        project, song = row(connection, project_id)
        if project["status"] != "active":
            raise ReferenceError(409, "project_deleting", "Retry deleting this project first.")
        if not song:
            raise ReferenceError(404, "song_not_found", "This project has no song.")
        if song["filename"]:
            projects.media_path(project_id, song["filename"]).unlink(missing_ok=True)
        connection.execute("DELETE FROM songs WHERE project_id=?", (project_id,))
        connection.execute(
            "UPDATE projects SET updated_at=? WHERE id=?", (projects.now(), project_id)
        )
    return read(project_id)


async def upload(project_id, request):
    projects.identifier(project_id)
    if projects.operation_lock.locked():
        raise ReferenceError(
            503, "inspection_busy", "A project operation is running. Please retry shortly."
        )
    async with projects.operation_lock:
        old = await projects.storage_call(begin, project_id)
        try:
            async with clips.staged_clip(
                request,
                projects.DATA_DIR / "project-staging",
                validate=validate_type,
                probe=probe,
                prefix="song",
            ) as (details, path, digest):
                await projects.storage_call(retain, project_id, path, details, digest, old)
        except BaseException:
            if old is None:  # A failed replacement leaves the current song as it was.
                await projects.storage_call(abort, project_id)
            raise
        return await projects.storage_call(read, project_id)


def source(project_id, stop=None, deadline=None):
    """The ready song file, for its beats and for rendering it as the output audio."""
    result = read(project_id)
    if result.status != "ready":
        raise ReferenceError(409, "song_required", "Upload a song first.")
    with projects.database() as connection:
        _, song = row(connection, project_id)
    path = projects.media_path(project_id, song["filename"])
    if color.digest(path, stop, deadline, max_bytes=clips.MAX_FILE) != result.song.sha256:
        raise ReferenceError(409, "source_changed", "The saved song no longer matches its hash.")
    return {
        "path": path,
        "reference_operation_id": result.song.sha256,  # The lifecycle's source-generation token.
        "identity": Identity(media_sha256=result.song.sha256),
    }


def pipeline(current_source, directory, stop, deadline):
    import camera_motion  # Imports reference_jobs, which routes analyses to this module.

    directory.mkdir(parents=True, exist_ok=False)
    engine._control.stop = stop
    try:
        color.guard(stop, deadline)
        np = camera_motion.numpy()
        if np is None:
            raise engine.RetrievalFailure(
                "numpy_unavailable", "Finding beats needs the optional visual extra (NumPy)."
            )
        path = current_source["path"]
        samples = pacing_analysis.reference_audio(
            np, path, directory, deadline, limit=MAX_SECONDS + 0.1
        )
        if samples is None or not len(samples):
            raise engine.RetrievalFailure("audio_unavailable", "The song has no readable audio.")
        rhythm = beats.analyze(np, samples)
        accent, energy = beats.beat_features(np, samples, rhythm.beats)
        identity = current_source["identity"]
        if color.digest(path, stop, deadline, max_bytes=clips.MAX_FILE) != identity.media_sha256:
            raise ReferenceError(409, "source_changed", "The song changed during analysis.")
        return current_source, Blueprint(
            analyzed_at=projects.now(),
            source=identity,
            analyzed_seconds=len(samples) / beats.SR,
            rhythm=rhythm,
            features=Features(accent=accent, energy=energy),
        )
    except TimeoutError:
        raise engine.RetrievalFailure("timeout", "Finding beats exceeded its time bound.") from None
    except engine.ProcessCleanupError:
        raise engine.RetrievalFailure(
            "cleanup_failure",
            "Owned beat processing is unconfirmed stopped; staging retained.",
            False,
        ) from None
    except engine.ProbeInterrupted:
        raise engine.RetrievalFailure("interrupted", "Finding beats was interrupted.") from None
    except engine.SizeLimit:
        raise engine.RetrievalFailure(
            "temporary_size_limit", "Decoded song audio exceeded its size limit."
        ) from None
    except ReferenceError as exc:
        raise engine.RetrievalFailure(exc.code, exc.message) from None
    except (ValueError, TypeError, KeyError, IndexError, UnicodeError, engine.ToolOutputError):
        raise engine.RetrievalFailure("decode_failed", "The song could not be decoded.") from None
    finally:
        engine._control.stop = None


component = sys.modules[__name__]
staging = partial(color.staging, component=component)
clean_stage = partial(color.clean_stage, component=component)
fail_operation = partial(color.fail_operation, component=component)
get_operation = partial(color.get_operation, component=component)
commit = partial(color.commit, component=component)
prepare_delete = partial(color.prepare_delete, component=component)
compensate = color.compensate


def reusable(project_id):
    """The current beats operation, unless its beats lack the features cutting styles need."""
    current = get_operation(project_id, True)
    if current.status == "ready" and current.blueprint and current.blueprint.features is None:
        return None
    return current


def begin_operation(project_id):
    """Start finding the beats. Beats found before cutting styles lack features: find them again."""
    current = get_operation(project_id, True)
    if current.status == "ready" and current.blueprint and current.blueprint.features is None:
        fail_operation(
            project_id,
            str(current.operation_id),
            engine.RetrievalFailure("features_missing", "Find the beats again for cutting styles."),
        )
    return color.begin_operation(project_id, component=component)


def binding(project_id):
    """(blueprint, binding) of the song's ready beats."""
    result = get_operation(project_id, True)
    if result.status != "ready" or not result.blueprint:
        raise ReferenceError(409, "rhythm_required", "Find the song's beats first.")
    blueprint = result.blueprint
    return blueprint, Binding(
        source=blueprint.source,
        operation_id=result.operation_id,
        algorithm_version=blueprint.algorithm_version,
        analyzed_at=blueprint.analyzed_at,
    )


def recover():
    """Drop unfinished uploads, recheck retained songs, then fail interrupted beat analyses."""
    with projects.database() as connection:
        connection.execute("DELETE FROM songs WHERE state='staging'")
        records = connection.execute("SELECT * FROM songs").fetchall()
    for song in records:
        valid = False
        try:
            path = projects.media_path(song["project_id"], song["filename"])
            details = SongDetails.model_validate_json(song["metadata"])
            if path.is_file() and path.stat().st_size == details.size_bytes:
                with path.open("rb") as file:
                    valid = hashlib.file_digest(file, "sha256").hexdigest() == song["sha256"]
        except (OSError, ValueError, TypeError, ReferenceError):
            logger.exception("Retained song unavailable during reconciliation")
        with projects.database() as connection:
            connection.execute(
                "UPDATE songs SET state=? WHERE project_id=?",
                ("ready" if valid else "unavailable", song["project_id"]),
            )
    color.recover(component=component)
