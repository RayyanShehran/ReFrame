"""Reviewed caption proposals; the shared media worker owns inference and cleanup.

Reference projects transcribe a completed render. Song projects transcribe the song itself (its
first 120 s), keep the heard words, and can retime pasted lyrics to them (song_lyrics.py).
"""

import sys
import uuid
from decimal import ROUND_FLOOR
from functools import partial
from typing import Literal

from pydantic import Field, model_serializer, model_validator

import audio_settings
import captions
import color_analysis as color
import edit_plan
import projects
import reference_engine as engine
import song_lyrics
import songs
import transcribe_local as adapter
import video_render as render
from references import ReferenceError

SONG_FIELDS = ("song", "duration_seconds", "words", "speech", "heard", "lyrics", "alignment")
SONG_FIELDS += ("matched_words", "lyric_words")

TABLE = "transcription_operations"
STAGING = "transcription-staging"
TOTAL_SECONDS = 300
ALGORITHM = adapter.ALGORITHM
component = sys.modules[__name__]
staging = partial(color.staging, component=component)
clean_stage = partial(color.clean_stage, component=component)
fail_operation = partial(color.fail_operation, component=component)
prepare_delete = partial(color.prepare_delete, component=component)
recover = partial(color.recover, component=component)
compensate = color.compensate


class GenerateRequest(color.Schema):
    language: Literal["auto", "en", "ar"] = "auto"
    replace: bool = Field(default=False, strict=True)


Seconds = Field(ge=0, le=120, allow_inf_nan=False)


class Word(color.Schema):
    start: float = Seconds
    end: float = Seconds
    word: str = Field(min_length=1, max_length=200)


class Proposal(color.Schema):
    schema_version: Literal[1] = 1
    algorithm_version: Literal["base-word-cues-v1"] = ALGORITHM
    model_repository: Literal["Systran/faster-whisper-base"] = adapter.REPOSITORY
    model_revision: Literal["ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"] = adapter.REVISION
    versions: dict[str, str]
    requested_language: Literal["auto", "en", "ar"]
    detected_language: str = Field(min_length=1, max_length=10)
    # A render's proposal binds the output; a song's binds the song and its output length.
    output_id: uuid.UUID | None = None
    output_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    binding: captions.AutomaticBinding | None = None
    cues: list[captions.Cue] = Field(max_length=200)
    generated_at: str
    song: songs.Identity | None = None
    duration_seconds: float | None = Field(default=None, gt=0, le=120, allow_inf_nan=False)
    words: list[Word] | None = Field(default=None, max_length=10000)  # What the model heard.
    speech: list[tuple[float, float]] | None = Field(default=None, max_length=adapter.MAX_SPEECH)
    heard: list[captions.Cue] | None = Field(default=None, max_length=200)  # Cues before lyrics.
    lyrics: str | None = Field(default=None, max_length=song_lyrics.MAX_CHARS)
    alignment: Literal["heard", "lyrics", "spread"] | None = None
    matched_words: int | None = Field(default=None, ge=0)
    lyric_words: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def bound(self):
        render_bound = None not in (self.output_id, self.output_sha256, self.binding)
        song_bound = None not in (self.song, self.duration_seconds, self.words, self.heard)
        if render_bound == song_bound:
            raise ValueError("A proposal binds either a render or a song.")
        return self

    @model_serializer(mode="wrap")
    def unset_song_fields(self, handler):
        """Leave out unset song fields, so render proposals serialize as before."""
        data = handler(self)
        for key in SONG_FIELDS:
            if data.get(key) is None:
                data.pop(key, None)
        return data


class Operation(color.Schema):
    operation_id: str | None = None
    status: Literal["idle", "running", "ready", "failed"] = "idle"
    started_at: str | None = None
    finished_at: str | None = None
    failure_code: str | None = None
    message: str | None = None
    proposal: Proposal | None = None
    stale: bool = False


class ApplyRequest(color.Schema):
    operation_id: uuid.UUID
    expected_caption_revision: int = Field(ge=0, strict=True)
    replace: bool = Field(default=False, strict=True)
    cues: list[captions.Cue] = Field(min_length=1, max_length=200)


class LyricsRequest(color.Schema):
    operation_id: uuid.UUID
    lyrics: str = Field(max_length=song_lyrics.MAX_CHARS)  # Empty: back to the heard words.


class Application(color.Schema):
    cues: list[captions.Cue]
    timeline: captions.Timeline
    automatic_proposal_id: uuid.UUID
    provenance: Literal["automatic_transcription"] = "automatic_transcription"


def binding(project_id, timeline, stop=None, deadline=None):
    current_audio = audio_settings.read(project_id)
    if current_audio.status == "stale":
        raise ReferenceError(
            409, "audio_stale", "Save valid audio choices and render before generation."
        )
    return captions.AutomaticBinding(
        timeline=captions.timeline(
            project_id,
            timeline.mode,
            timeline.plan_revision,
            expected_sequence_revision=timeline.sequence_revision,
            stop=stop,
            deadline=deadline,
        ),
        audio=current_audio.settings,
    )


def song_source(project_id, stop=None, deadline=None):
    """The song file, where its used part starts and that part's length: what the video plays."""
    current = songs.source(project_id, stop, deadline)
    start, end = current["window"]
    frames = min(edit_plan.frames(end - start, ROUND_FLOOR), 3600)
    return {
        "path": current["path"],
        "song": current["identity"],
        "offset": start,
        "duration": frames / 30,
    }


def source(project_id, stop=None, deadline=None):
    if projects.is_song(project_id):
        return song_source(project_id, stop, deadline)
    with projects.database() as connection:
        project = projects.row_project(connection, project_id)
        if project["status"] != "active":
            raise ReferenceError(409, "project_deleting", "Project deletion is in progress.")
        row = connection.execute(
            "SELECT metadata FROM render_outputs WHERE project_id=?", (project_id,)
        ).fetchone()
    if not row:
        raise ReferenceError(409, "render_required", "Render a completed video with audio first.")
    output = render.Output.model_validate_json(row[0])
    project_details = projects.get_project(project_id)
    if project_details.clip_status != "ready" or not project_details.clip:
        raise ReferenceError(409, "footage_unavailable", "Restore valid footage before generation.")
    if not output.has_audio:
        raise ReferenceError(
            409,
            "audio_unavailable",
            "This output is muted or has no audio. Save an available audio mode and render first.",
        )
    timeline = captions.Timeline(
        mode="sequence" if output.spec.sequence else "cuts" if output.spec.edit_plan else "whole",
        footage=output.spec.footage.source,
        sequence_revision=output.spec.sequence.revision if output.spec.sequence else None,
        sequence_sources={str(s.clip_id): s.source_hash for s in output.spec.sequence.slots}
        if output.spec.sequence
        else {},
        duration_seconds=output.spec.sequence.output_frames / 30
        if output.spec.sequence
        else output.spec.edit_plan.output_frames / 30
        if output.spec.edit_plan
        else project_details.clip.duration_seconds,
        plan_revision=output.spec.edit_plan.revision if output.spec.edit_plan else None,
    )
    expected = captions.AutomaticBinding(timeline=timeline, audio=output.spec.audio)
    if binding(project_id, timeline, stop, deadline) != expected:
        raise ReferenceError(
            409, "render_outdated", "Audio or timeline changed. Render saved settings first."
        )
    path = render.destination(project_id, output.output_id)
    if color.digest(path, stop, deadline, max_bytes=render.MAX_BYTES) != output.sha256:
        raise ReferenceError(409, "source_changed", "The completed output changed. Render again.")
    return {"path": path, "output": output, "binding": expected}


def get_operation(project_id, require_active=False):
    with projects.database() as connection:
        project = projects.row_project(connection, projects.identifier(project_id))
        if require_active and project["status"] != "active":
            raise ReferenceError(409, "project_deleting", "Project deletion is in progress.")
        row = connection.execute(
            f"SELECT * FROM {TABLE} WHERE project_id=?", (project_id,)
        ).fetchone()
    if not row:
        return Operation()
    proposal = Proposal.model_validate_json(row["blueprint"]) if row["blueprint"] else None
    stale, message = False, row["message"]
    if proposal and proposal.song:
        current = songs.read(project_id)
        if not current.song or current.song.sha256 != proposal.song.media_sha256:
            stale, message = True, "The song changed. Read the lyrics from the song again."
        elif songs.identity(current.song) != proposal.song:
            stale, message = True, "The song's trim changed. Read the lyrics again."
    elif proposal:
        try:
            if binding(project_id, proposal.binding.timeline) != proposal.binding:
                raise ReferenceError(
                    409, "proposal_stale", "Audio or timeline changed; regenerate captions."
                )
        except ReferenceError:
            stale, message = True, "Audio or timeline changed; regenerate captions before applying."
    return Operation(
        operation_id=row["operation_id"],
        status=row["state"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        failure_code=row["failure_code"],
        message=message,
        proposal=proposal,
        stale=stale,
    )


def reusable(project_id, request):
    current = get_operation(project_id, True)
    if current.status == "running":
        return current
    if current.status == "ready" and not request.replace:
        if current.stale or current.proposal.requested_language != request.language:
            raise ReferenceError(
                409, "proposal_stale", "Regenerate explicitly for current audio/language."
            )
        return current
    return None


def source_hash(value):
    return value["song"].media_sha256 if "song" in value else value["output"].sha256


def begin_operation(project_id, request):
    current = reusable(project_id, request)
    if current:
        return current, None
    value = source(project_id)
    previous = get_operation(project_id)
    if previous.operation_id:
        prepare_delete(project_id)
    operation_id = str(uuid.uuid4())
    with projects.database() as connection:
        connection.execute(f"DELETE FROM {TABLE} WHERE project_id=?", (project_id,))
        connection.execute(
            f"INSERT INTO {TABLE}(project_id,operation_id,state,started_at,"
            "source_hash,algorithm_version) VALUES (?,?,'running',?,?,?)",
            (project_id, operation_id, projects.now(), source_hash(value), ALGORITHM),
        )
    value["language"] = request.language
    return get_operation(project_id), value


def song_pipeline(value, directory, stop, deadline):
    cues, language, versions, words, speech = adapter.transcribe(
        value["path"],
        value["duration"],
        value["language"],
        directory,
        stop,
        deadline,
        audio_only=True,
        offset=value["offset"],
    )
    return value, Proposal(
        versions=versions,
        requested_language=value["language"],
        detected_language=language,
        song=value["song"],
        duration_seconds=value["duration"],
        cues=cues,
        heard=cues,
        words=[Word(start=a, end=b, word=w) for a, b, w in words],
        speech=speech,
        alignment="heard",
        generated_at=projects.now(),
    )


def pipeline(value, directory, stop, deadline):
    directory.mkdir(parents=True, exist_ok=False)
    if "song" in value:
        return song_pipeline(value, directory, stop, deadline)
    cues, language, versions = adapter.run(
        value["path"],
        value["output"].duration_seconds,
        value["language"],
        directory,
        stop,
        deadline,
    )
    proposal = Proposal(
        versions=versions | {"ffmpeg": value["output"].ffmpeg_version},
        requested_language=value["language"],
        detected_language=language,
        output_id=value["output"].output_id,
        output_sha256=value["output"].sha256,
        binding=value["binding"],
        cues=cues,
        generated_at=projects.now(),
    )
    return value, proposal


def commit(project_id, operation_id, value, proposal, stop, deadline):
    color.guard(stop, deadline)
    if proposal.song:
        current = songs.read(project_id).song
        changed = (
            not current
            or songs.identity(current) != proposal.song
            or color.digest(value["path"], stop, deadline, max_bytes=songs.clips.MAX_FILE)
            != proposal.song.media_sha256
        )
    else:
        changed = (
            binding(project_id, proposal.binding.timeline, stop, deadline) != proposal.binding
            or color.digest(value["path"], stop, deadline, max_bytes=render.MAX_BYTES)
            != proposal.output_sha256
        )
    if changed:
        raise engine.RetrievalFailure(
            "source_changed", "Audio, timeline or output changed during generation."
        )
    clean_stage(operation_id)
    color.guard(stop, deadline)
    with projects.database() as connection:
        project = projects.row_project(connection, project_id)
        row = connection.execute(
            f"SELECT * FROM {TABLE} WHERE project_id=?", (project_id,)
        ).fetchone()
        if (
            project["status"] != "active"
            or not row
            or row["operation_id"] != operation_id
            or row["state"] != "running"
        ):
            raise engine.RetrievalFailure(
                "interrupted", "The caption operation is no longer current."
            )
        color.guard(stop, deadline)
        connection.execute(
            f"UPDATE {TABLE} SET state='ready',blueprint=?,finished_at=? "
            "WHERE project_id=? AND operation_id=?",
            (proposal.model_dump_json(), projects.now(), project_id, operation_id),
        )


def validated_proposal(project_id, operation_id):
    result = get_operation(project_id, True)
    if result.operation_id != str(operation_id) or result.status != "ready" or result.stale:
        raise ReferenceError(409, "proposal_stale", "Regenerate a current caption proposal first.")
    return result.proposal


def apply(project_id, request):
    proposal = validated_proposal(project_id, request.operation_id)
    saved = captions.record(project_id)
    captions.revision_check(saved, request.expected_caption_revision)
    if saved and captions.Track.model_validate_json(saved["track"]).cues and not request.replace:
        raise ReferenceError(
            409, "caption_replace_required", "Confirm replacing the existing caption draft."
        )
    # A song's captions bind the current slots: the song plays from 0 s under any of them.
    timeline = (
        captions.timeline(project_id, "sequence") if proposal.song else proposal.binding.timeline
    )
    try:
        captions.Choices(cues=request.cues)
        captions.validate_duration(request.cues, timeline.duration_seconds)
    except ValueError as exc:
        raise ReferenceError(422, "invalid_caption", str(exc).split("\n")[0]) from None
    return Application(
        cues=request.cues,
        timeline=timeline,
        automatic_proposal_id=request.operation_id,
    )


def lyrics(project_id, request):
    """Retime pasted lyrics to a song proposal's heard words; empty restores the heard cues."""
    proposal = validated_proposal(project_id, request.operation_id)
    if not proposal.song:
        raise ReferenceError(409, "reference_project", "Pasted lyrics are for song projects.")
    text = request.lyrics.strip()
    update = {"cues": proposal.heard, "lyrics": None, "alignment": "heard"}
    update |= {"matched_words": None, "lyric_words": None}
    if text:
        if len(song_lyrics.lines_of(text)) > song_lyrics.MAX_LINES:
            raise ReferenceError(422, "lyrics_too_long", "Paste at most 200 lines of lyrics.")
        words = [(w.start, w.end, w.word) for w in proposal.words]
        cues, mode, matched, total = song_lyrics.align(
            text, words, proposal.speech or [], proposal.duration_seconds
        )
        update = {"cues": cues, "lyrics": text, "alignment": mode}
        update |= {"matched_words": matched, "lyric_words": total}
    retimed = Proposal.model_validate(proposal.model_dump() | update)
    with projects.database() as connection:
        connection.execute(
            f"UPDATE {TABLE} SET blueprint=? WHERE project_id=? AND operation_id=? "
            "AND state='ready'",
            (retimed.model_dump_json(), project_id, str(request.operation_id)),
        )
    return get_operation(project_id)


def discard(project_id):
    current = get_operation(project_id, True)
    if current.status == "running":
        raise ReferenceError(409, "transcription_running", "Wait for generation before discarding.")
    prepare_delete(project_id)
    with projects.database() as connection:
        connection.execute(f"DELETE FROM {TABLE} WHERE project_id=?", (project_id,))
    return Operation()
