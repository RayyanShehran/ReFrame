"""Revision-bound, color-only local renders using the existing owned media worker."""

import json
import logging
import math
import re
import shutil
import uuid
from fractions import Fraction
from functools import partial
from typing import Literal

from pydantic import Field
from starlette.responses import FileResponse

import audio_settings as audio_choices
import camera_motion as motion_copy
import captions as caption_tracks
import clip_library
import color_analysis as color
import color_recipe as recipe
import edit_plan as cuts
import font_assets
import footage_analysis as footage
import framing as framing_choices
import grading as grading_choices
import projects
import reference_engine as engine
import sequence as sequences
import songs
from references import ReferenceError

logger = logging.getLogger(__name__)
VERSION = "sdr-eq-mp4-v2"
CUTS_VERSION = "sdr-eq-mp4-v3"
AUDIO_VERSION = "sdr-eq-mp4-v4"
CAPTION_VERSION = "sdr-eq-mp4-v5"
FRAMING_VERSION = "sdr-eq-mp4-v6"
STYLE_VERSION = "sdr-eq-mp4-v7"
ANIMATION_VERSION = "sdr-eq-mp4-v8"
BLUR_VERSION = "sdr-eq-mp4-v14"
BLACK_VERSION = "sdr-eq-mp4-v15"
FLASH_VERSION = "sdr-eq-mp4-v13"  # v9-v12 are the sequence, grading and camera-motion renders.
TOTAL_SECONDS = 300
MAX_BYTES = 100 * 1024 * 1024
TEMP_BUDGET = 120 * 1024 * 1024
TABLE = "render_operations"
STAGING = "render-staging"
staging = partial(color.staging, component=__import__(__name__))
clean_stage = partial(color.clean_stage, component=__import__(__name__))


class Settings(color.Schema):
    container: Literal["mp4"] = "mp4"
    video_codec: Literal["libx264"] = "libx264"
    pixel_format: Literal["yuv420p"] = "yuv420p"
    fps: Literal[30] = 30
    crf: Literal[20] = 20
    preset: Literal["veryfast"] = "veryfast"
    audio_codec: Literal["aac"] = "aac"
    audio_rate: Literal[48000] = 48000
    audio_bitrate: Literal["128k"] = "128k"
    landscape: tuple[Literal[1280], Literal[720]] = (1280, 720)
    portrait: tuple[Literal[720], Literal[1280]] = (720, 1280)
    faststart: Literal[True] = True


class Spec(color.Schema):
    schema_version: Literal[1] = 1
    renderer_version: str = Field(default=VERSION, pattern=r"^sdr-eq-mp4-v[1-9][0-9]*$")
    recipe_revision: int = Field(ge=0, strict=True)
    reference: recipe.ReferenceBinding | None
    footage: recipe.FootageBinding
    effective: recipe.Values
    settings: Settings = Field(default_factory=Settings)
    edit_plan: cuts.Plan | None = None
    sequence: sequences.Sequence | None = None
    audio: audio_choices.Settings = Field(default_factory=audio_choices.Settings)
    captions: caption_tracks.Track = Field(default_factory=caption_tracks.Track)
    framing: framing_choices.Settings = Field(default_factory=framing_choices.Settings)
    grading: grading_choices.Snapshot | None = None
    camera_motion: motion_copy.Settings | None = None


class Output(color.Schema):
    output_id: uuid.UUID
    spec: Spec
    size_bytes: int = Field(gt=0, le=MAX_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    width: int = Field(ge=2, le=1280)
    height: int = Field(ge=2, le=1280)
    duration_seconds: float = Field(gt=0, le=120.1, allow_inf_nan=False)
    has_audio: bool
    decoded_frames: int = Field(gt=0, le=3603)
    decoded_audio_samples: int = Field(ge=0, le=5764800)
    font_warnings: list[str] = Field(default_factory=list)
    ffmpeg_version: str
    created_at: str


class Operation(color.Schema):
    operation_id: str | None = None
    status: Literal["idle", "running", "ready", "failed"] = "idle"
    spec: Spec | None = None
    output: Output | None = None
    outdated: bool = False
    started_at: str | None = None
    finished_at: str | None = None
    failure_code: str | None = None
    message: str | None = None


class RenderRequest(color.Schema):
    expected_revision: int = Field(ge=0, strict=True)
    expected_plan_revision: int | None = Field(default=None, ge=1, strict=True)
    expected_audio_revision: int | None = Field(default=None, ge=0, strict=True)
    expected_caption_revision: int | None = Field(default=None, ge=0, strict=True)
    expected_framing_revision: int | None = Field(default=None, ge=0, strict=True)
    expected_sequence_revision: int | None = Field(default=None, ge=1, strict=True)
    expected_grading_revision: int | None = Field(default=None, ge=0, strict=True)
    expected_motion_revision: int | None = Field(default=None, ge=0, strict=True)


def destination(project_id, output_id):
    return (
        projects.DATA_DIR
        / "projects"
        / projects.identifier(project_id)
        / f"render-{uuid.UUID(projects.identifier(str(output_id))).hex}.mp4"
    )


def specification(
    project_id,
    expected_revision,
    expected_plan_revision=None,
    expected_audio_revision=None,
    expected_caption_revision=None,
    expected_framing_revision=None,
    expected_sequence_revision=None,
    expected_grading_revision=None,
    expected_motion_revision=None,
    *,
    caption_override=None,
):
    settings = grading_choices.read_settings(project_id)
    if settings.revision != (expected_grading_revision or 0):
        raise ReferenceError(
            409, "revision_conflict", "Include the current saved color-mode revision."
        )
    # Song projects have no reference colours: no recipe and no grading apply to them.
    song = projects.is_song(project_id)
    result = recipe.read(project_id) if settings.mode == "basic" and not song else None
    if result and result.status != "ready":
        raise ReferenceError(409, "recipe_stale", "Save a valid Basic recipe before rendering.")
    if result and result.recipe.revision != expected_revision:
        raise ReferenceError(409, "revision_conflict", "Recipe changed. Reload before rendering.")
    source = footage.source(project_id)
    original_id = uuid.UUID(source["identity"].clip_id[5:37])
    _, original_clip = clip_library.source(project_id, original_id)
    clip_binding = (
        result.recipe.footage
        if result
        else recipe.FootageBinding(
            source=source["identity"],
            operation_id=original_id,
            schema_version=1,
            algorithm_version="retained-source-v1",
            analyzed_at=original_clip.saved_at,
        )
    )
    sequence = None
    if expected_sequence_revision is not None:
        if expected_plan_revision is not None:
            raise ReferenceError(422, "invalid_mode", "Choose cuts or sequence, not both.")
        saved_sequence = sequences.read(project_id)
        if saved_sequence.status != "ready":
            raise ReferenceError(
                409,
                "sequence_not_ready",
                saved_sequence.message or "Save all slot assignments first.",
            )
        sequence = saved_sequence.sequence
        if sequence.revision != expected_sequence_revision:
            raise ReferenceError(
                409, "revision_conflict", "Sequence changed. Reload before rendering."
            )
    plan = None
    if expected_plan_revision is not None:
        result_plan = cuts.read(project_id)
        if result_plan.status != "ready":
            raise ReferenceError(409, "plan_stale", "Save a valid cut plan before rendering cuts.")
        if result_plan.plan.revision != expected_plan_revision:
            raise ReferenceError(
                409, "revision_conflict", "Cut plan changed. Reload before rendering."
            )
        plan = result_plan.plan
    audio = audio_choices.read(project_id)
    if audio.status == "stale":
        raise ReferenceError(409, "audio_stale", "Save valid audio choices before rendering.")
    if expected_audio_revision is None:
        # Old clients are compatible only while the default original mode is unchanged.
        if audio.settings.revision:
            raise ReferenceError(
                409, "revision_conflict", "Include the saved audio revision before rendering."
            )
    elif expected_audio_revision != audio.settings.revision:
        raise ReferenceError(409, "revision_conflict", "Audio changed. Reload before rendering.")
    caption = caption_tracks.read(project_id)
    if caption_override is not None:
        caption = caption.model_copy(update={"track": caption_override})
    if expected_caption_revision is None:
        if caption.track.revision:
            raise ReferenceError(409, "revision_conflict", "Include the saved caption revision.")
    elif expected_caption_revision != caption.track.revision:
        raise ReferenceError(409, "revision_conflict", "Captions changed. Reload before rendering.")
    if caption.track.enabled:
        selected = caption_tracks.timeline(
            project_id,
            "sequence" if sequence else "cuts" if plan else "whole",
            expected_plan_revision,
            expected_sequence_revision=expected_sequence_revision,
        )
        if caption.status != "ready" or caption.track.timeline != selected:
            raise ReferenceError(
                409,
                "captions_stale",
                "Rebind and save captions for this output timeline before rendering.",
            )
    saved_framing = framing_choices.read(project_id).settings
    framing_choices.validate(project_id, saved_framing, sequence)
    if expected_framing_revision is None:
        if saved_framing.revision:
            raise ReferenceError(409, "revision_conflict", "Include the saved framing revision.")
    elif expected_framing_revision != saved_framing.revision:
        raise ReferenceError(409, "revision_conflict", "Framing changed. Reload before rendering.")
    grade = (
        grading_choices.snapshot(
            project_id,
            [original_id] + ([s.clip_id for s in sequence.slots] if sequence else []),
            sequence.slots if sequence else [],
        )
        if settings.revision and not song
        else None
    )
    motion = motion_copy.render_binding(project_id, expected_motion_revision, sequence)
    return Spec(
        camera_motion=motion,
        grading=grade,
        framing=saved_framing,
        sequence=sequence,
        renderer_version=BLACK_VERSION
        if sequence and any(slot.black_in or slot.black_out for slot in sequence.slots)
        else BLUR_VERSION
        if sequence and any(slot.blur_in or slot.blur_out for slot in sequence.slots)
        else FLASH_VERSION
        if sequence and any(slot.flash for slot in sequence.slots)
        else motion_copy.ROTATION_RENDERER_VERSION
        if motion_copy.rotates(motion)
        else motion_copy.RENDERER_VERSION
        if motion_copy.applies(motion)
        else "sdr-eq-mp4-v10"
        if grade
        else "sdr-eq-mp4-v9"
        if sequence
        else ANIMATION_VERSION
        if caption.track.animation.mode != "none"
        else STYLE_VERSION
        if caption.track.style.font != "default"
        or caption.track.style.model_dump(exclude={"color", "size", "placement"})
        != caption_tracks.Style().model_dump(exclude={"color", "size", "placement"})
        or caption.track.style.color not in {"white", "yellow"}
        else FRAMING_VERSION
        if saved_framing.revision
        else CAPTION_VERSION
        if caption.track.revision
        else AUDIO_VERSION
        if audio.settings.revision
        else CUTS_VERSION
        if plan
        else VERSION,
        audio=audio.settings,
        captions=caption.track,
        edit_plan=plan,
        recipe_revision=result.recipe.revision if result else 0,
        reference=result.recipe.reference if result else None,
        footage=clip_binding,
        effective=result.effective if result else recipe.Values(),
    )


def get_operation(project_id, require_active=False):
    projects.identifier(project_id)
    with projects.database() as connection:
        project = projects.row_project(connection, project_id)
        if project["status"] != "active":
            raise ReferenceError(409, "project_deleting", "Retry project deletion first.")
        row = connection.execute(
            "SELECT * FROM render_operations WHERE project_id=?", (project_id,)
        ).fetchone()
        completed = connection.execute(
            "SELECT * FROM render_outputs WHERE project_id=?", (project_id,)
        ).fetchone()
    output = Output.model_validate_json(completed["metadata"]) if completed else None
    if output:
        path = destination(project_id, output.output_id)
        try:
            valid = (
                path.is_file()
                and path.stat().st_size == output.size_bytes
                and color.digest(path, max_bytes=MAX_BYTES) == output.sha256
            )
        except ReferenceError as exc:
            if exc.code == "deadline":
                raise
            valid = False
        if not valid:
            path.unlink(missing_ok=True)
            with projects.database() as connection:
                connection.execute("DELETE FROM render_outputs WHERE project_id=?", (project_id,))
                if row and row["state"] != "running":
                    connection.execute(
                        "UPDATE render_operations SET state='failed',"
                        "failure_code='output_unavailable',message=? WHERE project_id=?",
                        (
                            "The saved render is missing or changed. Retry rendering explicitly.",
                            project_id,
                        ),
                    )
            return get_operation(project_id, require_active)
    spec = Spec.model_validate_json(row["spec"]) if row else None
    outdated = False
    if spec or output:
        try:
            bound = output.spec if output else spec
            current_plan = cuts.read(project_id) if bound.edit_plan else None
            grade_settings = grading_choices.read_settings(project_id)
            # A song project has no color recipe; its renders are bound to recipe revision 0.
            basic = grade_settings.mode == "basic" and not projects.is_song(project_id)
            current = recipe.read(project_id) if basic else None
            current_audio = audio_choices.read(project_id)
            current_captions = caption_tracks.read(project_id)
            outdated = (
                (current is not None and current.status != "ready")
                or (current_plan is not None and current_plan.status != "ready")
                or current_audio.status == "stale"
                or specification(
                    project_id,
                    current.recipe.revision if current and current.recipe else 0,
                    current_plan.plan.revision if current_plan and current_plan.plan else None,
                    current_audio.settings.revision,
                    current_captions.track.revision,
                    framing_choices.read(project_id).settings.revision,
                    sequences.read(project_id).sequence.revision if bound.sequence else None,
                    grade_settings.revision,
                    motion_copy.read(project_id).settings.revision,
                )
                != bound
            )
        except ReferenceError:
            outdated = True
    return Operation(
        operation_id=row["operation_id"] if row else None,
        status=row["state"] if row else "idle",
        spec=spec,
        output=output,
        outdated=outdated,
        started_at=row["started_at"] if row else None,
        finished_at=row["finished_at"] if row else None,
        failure_code=row["failure_code"] if row else None,
        message=row["message"] if row else None,
    )


def reusable(
    project_id,
    expected_revision,
    expected_plan_revision=None,
    expected_audio_revision=None,
    expected_caption_revision=None,
    expected_framing_revision=None,
    expected_sequence_revision=None,
    expected_grading_revision=None,
    expected_motion_revision=None,
):
    spec = specification(
        project_id,
        expected_revision,
        expected_plan_revision,
        expected_audio_revision,
        expected_caption_revision,
        expected_framing_revision,
        expected_sequence_revision,
        expected_grading_revision,
        expected_motion_revision,
    )
    current = get_operation(project_id, True)
    return current if current.status in {"running", "ready"} and current.spec == spec else None


def served_output(project_id, output_id):
    projects.identifier(output_id)
    operation = get_operation(project_id, True)
    output = operation.output
    if not output or str(output.output_id) != output_id:
        raise ReferenceError(404, "output_not_found", "This completed render is unavailable.")
    path = destination(project_id, output_id)
    return path, output, operation.outdated


class VideoResponse(FileResponse):
    """Serialize deletion/replacement until the framework finishes reading the file."""

    def __init__(self, project_id, output_id, download=False):
        self.project_id, self.output_id = project_id, output_id
        super().__init__(
            destination(project_id, output_id),
            media_type="video/mp4",
            filename=f"reframe-{output_id}.mp4",
            content_disposition_type="attachment" if download else "inline",
        )

    async def __call__(self, scope, receive, send):
        async with projects.operation_lock:
            _, output, outdated = await projects.storage_call(
                served_output, self.project_id, self.output_id
            )
            self.headers["X-Recipe-Revision"] = str(output.spec.recipe_revision)
            self.headers["X-Edit-Plan-Revision"] = (
                str(output.spec.edit_plan.revision) if output.spec.edit_plan else "none"
            )
            self.headers["X-Render-Outdated"] = str(outdated).lower()
            self.headers["X-Audio-Revision"] = str(output.spec.audio.revision)
            self.headers["X-Audio-Mode"] = output.spec.audio.mode
            self.headers["X-Caption-Revision"] = str(output.spec.captions.revision)
            self.headers["X-Framing-Revision"] = str(output.spec.framing.revision)
            self.headers["X-Output-Format"] = output.spec.framing.format
            self.headers["Cache-Control"] = "no-store"
            await super().__call__(scope, receive, send)


def begin_operation(
    project_id,
    expected_revision,
    expected_plan_revision=None,
    expected_audio_revision=None,
    expected_caption_revision=None,
    expected_framing_revision=None,
    expected_sequence_revision=None,
    expected_grading_revision=None,
    expected_motion_revision=None,
):
    current = reusable(
        project_id,
        expected_revision,
        expected_plan_revision,
        expected_audio_revision,
        expected_caption_revision,
        expected_framing_revision,
        expected_sequence_revision,
        expected_grading_revision,
        expected_motion_revision,
    )
    if current:
        return current, None
    prepare_delete(project_id)
    spec = specification(
        project_id,
        expected_revision,
        expected_plan_revision,
        expected_audio_revision,
        expected_caption_revision,
        expected_framing_revision,
        expected_sequence_revision,
        expected_grading_revision,
        expected_motion_revision,
    )
    source = footage.source(project_id)
    operation_id = str(uuid.uuid4())
    with projects.database() as connection:
        connection.execute("DELETE FROM render_operations WHERE project_id=?", (project_id,))
        connection.execute(
            "INSERT INTO render_operations(project_id,operation_id,state,started_at,spec) "
            "VALUES (?,?,'running',?,?)",
            (project_id, operation_id, projects.now(), spec.model_dump_json()),
        )
    return get_operation(project_id), {
        "path": source["path"],
        "spec": spec,
        "project_id": project_id,
    }


def fail_operation(project_id, operation_id, failure):
    with projects.database() as connection:
        connection.execute(
            "UPDATE render_operations SET state='failed',finished_at=?,failure_code=?,message=?,"
            "cleanup_safe=? WHERE project_id=? AND operation_id=?",
            (
                projects.now(),
                failure.code,
                failure.message,
                int(failure.cleanup_safe),
                project_id,
                operation_id,
            ),
        )


def tool(args, directory, label, deadline, seconds=300, limit=65536, *, temp_budget=TEMP_BUDGET):
    result = engine.run_command(
        args, directory, label, deadline, seconds, output_limit=limit, temp_budget=temp_budget
    )
    if result.returncode:
        raise engine.RetrievalFailure(
            "render_failed", "Video processing failed; raw tool output withheld."
        )
    return result.stdout


def probe(path, directory, deadline, *, temp_budget=TEMP_BUDGET, limit=120.1):
    """(video, audio, duration). An audio-only file (a song) returns no video stream."""
    raw = tool(
        [
            shutil.which("ffprobe") or "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-show_streams",
            "-show_format",
            "-of",
            "json",
            str(path),
        ],
        directory,
        "render-probe",
        deadline,
        10,
        temp_budget=temp_budget,
    )
    data = json.loads(raw)
    video = next(
        (
            s
            for s in data["streams"]
            if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in data["streams"] if s.get("codec_type") == "audio"), None)
    if not video and not audio:
        raise ValueError("No video or audio stream")
    duration = float((video or audio).get("duration", data["format"]["duration"]))
    if not math.isfinite(duration) or not 0 < duration <= limit:
        raise ValueError("Invalid duration")
    for field in ("width", "height", "index") if video else ():
        if type(video[field]) is not int or not 0 <= video[field] <= 4096:
            raise ValueError("Invalid video metadata")
    if audio and (type(audio["index"]) is not int or not 0 <= audio["index"] <= 4096):
        raise ValueError("Invalid audio metadata")
    return video, audio, duration


def resize_filter(width, height, metadata):
    return (
        f"scale={width}:{height}:flags=area:"
        f"in_range={'full' if metadata.color_range == 'pc' else 'limited'}:"
        "out_range=limited:in_color_matrix=bt709:out_color_matrix=bt709,"
        f"setsar=1,format=yuv420p{color.to_bt709(metadata)}"
    )


def color_filter(values):
    return (
        f"eq=brightness={values.brightness}:contrast={values.contrast}:"
        f"saturation={values.saturation}"
    )


def grading_filter(spec, directory, clip_id=None, slot=None):
    if not spec.grading or spec.grading.settings.mode == "basic":
        return color_filter(spec.effective)
    return grading_choices.filter_for(
        spec.grading, clip_id or uuid.UUID(spec.footage.source.clip_id[5:37]), directory, slot
    )


def blur_filter(slot, width, offset=0, frames=None):
    """A vertical blur over a slot's `blur_in` first and `blur_out` last frames, even throughout.

    `width` is the output's, which scales the strength. `offset` is the slot frame the rendered
    range starts at and `frames` its length (a preview renders part of a slot). Returns "" when no
    blurred frame is rendered.
    """
    frames = slot.duration_frames - offset if frames is None else frames
    filters = []
    for blur, start in (
        (slot.blur_in, 0),
        (slot.blur_out, slot.duration_frames - (slot.blur_out.frames if slot.blur_out else 0)),
    ):
        first = max(0, start - offset)
        last = min(frames, start + blur.frames - offset) - 1 if blur else -1
        if first > last:
            continue
        # yuv420p has half the rows in its colour planes, so they take half the strength.
        filters += [
            f"gblur=sigma=0:sigmaV={blur.strength * width / 720 / rows:.3f}:steps=3:planes={planes}"
            f":enable='between(n,{first},{last})'"
            for planes, rows in ((1, 1), (6, 2))
        ]
    return ",".join(["format=yuv420p", *filters]) if filters else ""


def black_filter(slot, offset=0, frames=None):
    """A black fill over a slot's `black_in` first and `black_out` last frames.

    `offset` and `frames` are the rendered part of the slot, as in `blur_filter`. Returns "" when
    no black frame is rendered.
    """
    frames = slot.duration_frames - offset if frames is None else frames
    boxes = []
    for start, end in (
        (0, slot.black_in or 0),
        (slot.duration_frames - (slot.black_out or 0), slot.duration_frames),
    ):
        first, last = max(0, start - offset), min(frames, end - offset) - 1
        if first <= last:
            boxes.append(f"drawbox=c=black:t=fill:enable='between(n,{first},{last})'")
    return ",".join(boxes)


def flash_filter(flash, duration, offset=0, frames=None):
    """A solid-colour fill per flash frame over a slot's last `flash.frames` of `duration` frames.

    `white` holds `peak`; `black` fades linearly from `peak` to black. `offset` is the slot frame
    the rendered range starts at and `frames` its length (a preview renders part of a slot).
    Returns "" when no flash frame is rendered.
    """
    frames = duration - offset if frames is None else frames
    boxes = []
    for k in range(flash.frames):
        n = duration - flash.frames + k - offset
        if not 0 <= n < frames:
            continue
        fading = flash.type == "black" and flash.frames > 1
        level = (
            round(flash.peak * (flash.frames - 1 - k) / (flash.frames - 1))
            if fading
            else flash.peak
        )
        boxes.append(f"drawbox=c=0x{level:02x}{level:02x}{level:02x}:t=fill:enable='eq(n,{n})'")
    return ",".join(boxes)


def whole_video_filter(resize, values, grade_filter=None):
    return f"setpts=PTS-STARTPTS,{resize},{grade_filter or color_filter(values)},fps=30:round=near"


def subtitle(track, project_id, directory, width, height, deadline, *, temp_budget=TEMP_BUDGET):
    if not track.enabled:
        return "", []
    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    capability = tool(
        [ffmpeg, "-hide_banner", "-h", "filter=ass"],
        directory,
        "render-caption-capability",
        deadline,
        5,
        8192,
        temp_budget=temp_budget,
    )
    if not re.search(rb"(?m)^Filter ass\s*$", capability):
        raise engine.RetrievalFailure(
            "captions_unavailable", "Install FFmpeg with the libass ASS filter to render captions."
        )
    fonts, family, warnings = font_assets.prepare_track(project_id, track, directory, deadline)
    return caption_tracks.subtitle_filter(
        track, directory, width, height, (fonts, family)
    ), warnings


def dimensions(video):
    return framing_choices.geometry(video, framing_choices.Settings())[1]


def decode_counts(raw, has_audio):
    frames = samples = 0
    for line in raw.decode("ascii").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 6 or not re.fullmatch(r"[0-9a-f]{64}", parts[5]):
            raise ValueError("Malformed decoded frame hashes")
        stream, dts, pts, duration, size = map(int, parts[:5])
        if duration <= 0 or size <= 0 or stream not in ({0, 1} if has_audio else {0}):
            raise ValueError("Empty decoded packet")
        if stream == 0:
            frames += 1
        else:
            samples += duration
    if not frames or (has_audio and not samples):
        raise ValueError("Missing decoded frames or audio samples")
    return frames, samples


def cut_graph(spec, video, audio, video_start, resize, audio_label="aout", grade_filter=None):
    """Chronological select concatenates video without buffering sixty video branches."""
    plan = spec.edit_plan
    selection = "+".join(
        f"gte(n,{s.source_start_frame})*lt(n,{s.source_end_frame})" for s in plan.segments
    )
    v = spec.effective
    graph = (
        f"[0:{video['index']}]setpts=PTS-STARTPTS,{resize},fps=30:round=near,"
        f"select='{selection}',setpts=N/(30*TB),"
        f"{grade_filter or color_filter(v)}[vout]"
    )
    if audio:
        count = len(plan.segments)
        graph += (
            f";[0:{audio['index']}]asetpts=PTS-{video_start}/TB,"
            "aresample=48000:async=1:first_pts=0,"
            f"apad=whole_len={plan.footage_frames * 1600},"
            f"atrim=end_sample={plan.footage_frames * 1600},"
            f"asplit={count}" + "".join(f"[a{i}]" for i in range(count))
        )
        for i, segment in enumerate(plan.segments):
            graph += (
                f";[a{i}]atrim=start_sample={segment.source_start_frame * 1600}:"
                f"end_sample={segment.source_end_frame * 1600},asetpts=PTS-STARTPTS[s{i}]"
            )
        graph += ";" + "".join(f"[s{i}]" for i in range(count))
        graph += f"concat=n={count}:v=0:a=1[{audio_label}]"
    if len(graph.encode("utf-8")) > 16 * 1024:
        raise engine.RetrievalFailure("graph_limit", "Cut filter graph exceeds its 16 KiB limit.")
    return graph


def audio_graph(spec, original, video_start, reference, reference_start, duration):
    """Reference is continuous output-time audio; only original follows footage cuts."""
    settings = spec.audio
    graph = []
    total = round(duration * 48000)
    if settings.mode in {"original", "mix"} and original:
        if spec.edit_plan:
            prefix = "[aorig]"
        else:
            prefix = f"[0:{original['index']}]asetpts=PTS-{video_start}/TB,atrim=start=0,"
        chain = f"volume={settings.original_volume / 100}"
        if settings.mode == "mix":
            chain = (
                "aresample=48000:async=1:first_pts=0,"
                "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"apad=whole_len={total},atrim=end_sample={total}," + chain
            )
        graph.append(prefix + chain + ("[original]" if settings.mode == "mix" else "[aout]"))
    if settings.mode in {"reference", "mix", "song"}:
        # A song plays from its trim start (0 s untrimmed); the reference may be offset.
        offset = (
            round((settings.song.start_seconds or 0) * 48000)
            if settings.mode == "song"
            else round(settings.reference_offset_seconds * 48000)
        )
        graph.append(
            f"[1:{reference['index']}]asetpts=PTS-{reference_start}/TB,"
            "aresample=48000:async=1:first_pts=0,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad=whole_len={offset + total},atrim=start_sample={offset}:"
            f"end_sample={offset + total},"
            f"asetpts=PTS-STARTPTS,volume={settings.reference_volume / 100}"
            + ("[reference]" if settings.mode == "mix" else "[aout]")
        )
    if settings.mode == "mix":
        graph.append(
            "[original][reference]amix=inputs=2:duration=longest:normalize=0:dropout_transition=0,"
            "alimiter=limit=0.95:attack=5:release=50:level=0:latency=1,"
            f"atrim=end_sample={total},asetpts=PTS-STARTPTS[aout]"
        )
    return ";".join(graph)


def assemble_sequence(
    source,
    directory,
    stop,
    deadline,
    ffmpeg,
    *,
    start_frame=0,
    end_frame=None,
    include_audio=True,
    temp_budget=TEMP_BUDGET,
):
    """One owned decode at a time; bounded intermediates feed the existing final encode."""
    from functools import partial

    run = partial(tool, temp_budget=temp_budget)
    spec = source["spec"]
    original_sequence = spec.sequence
    if end_frame is not None:
        clipped, cursor = [], 0
        for slot in original_sequence.slots:
            first = max(start_frame, slot.output_start_frame)
            last = min(end_frame, slot.output_end_frame)
            if first >= last:
                continue
            source_start = slot.source_start_frame + first - slot.output_start_frame
            clipped.append(
                slot.model_copy(
                    update={
                        "source_start_frame": source_start,
                        "source_end_frame": source_start + last - first,
                        "duration_frames": last - first,
                        "output_start_frame": cursor,
                        "output_end_frame": cursor + last - first,
                    }
                )
            )
            cursor += last - first
        spec = spec.model_copy(
            update={
                "sequence": original_sequence.model_copy(
                    update={"slots": clipped, "output_frames": cursor}
                )
            }
        )
    sources = sequences.validate(source["project_id"], spec.sequence, stop=stop, deadline=deadline)
    primary_video, _, _ = probe(source["path"], directory, deadline, temp_budget=temp_budget)
    _, canvas, _ = framing_choices.geometry(primary_video, spec.framing)
    original_audio = (
        include_audio
        and spec.audio.mode in {"original", "mix"}
        and any(clip.metadata.has_audio for _, clip in sources.values())
    )
    if include_audio and spec.audio.mode == "mix" and not original_audio:
        raise engine.RetrievalFailure(
            "audio_unavailable", "Mix requires audio in an assigned footage clip."
        )
    segments = []
    for index, slot in enumerate(spec.sequence.slots):
        color.guard(stop, deadline)
        path, clip = sources[slot.clip_id]
        video, audio, duration = probe(path, directory, deadline, temp_budget=temp_budget)
        if slot.source_end_frame > cuts.frames(duration, cuts.ROUND_FLOOR):
            raise ValueError("Selected range exceeds decoded source duration")
        video_start = float(video.get("start_time", 0))
        if not math.isfinite(video_start):
            raise ValueError("Invalid source timestamp")
        metadata = color.inspect_colors(video)
        # Evidence is bound to the original saved range, even for a short caption preview.
        binding_slot = next(s for s in original_sequence.slots if s.id == slot.id)
        active, scale, _, final, _ = framing_choices.transform(
            video, spec.framing, binding_slot, canvas=canvas
        )
        after = [grading_filter(spec, directory, slot.clip_id, slot)] + ([final] if final else [])
        samples = motion_copy.slot_samples(spec.camera_motion, binding_slot)
        # Fit moves the image inside its bars; Fill moves the final canvas crop.
        padded = not final.startswith("crop=")
        if samples:
            moved, notice = motion_copy.motion_filter(
                samples,
                *(scale if padded else canvas),
                offset=slot.source_start_frame - binding_slot.source_start_frame,
            )
            after.insert(1 if padded else len(after), moved)
            if notice:
                logger.info("Slot %s: %s", slot.id, notice)
        blur = blur_filter(
            binding_slot,
            canvas[0],
            slot.source_start_frame - binding_slot.source_start_frame,
            slot.duration_frames,
        )
        if blur:
            # Inside any bars, like camera motion, and after it.
            after.insert(len(after) - 1 if final and padded else len(after), blur)
        # Over any bars and the blur; a flash after the black covers it.
        black = black_filter(
            binding_slot,
            slot.source_start_frame - binding_slot.source_start_frame,
            slot.duration_frames,
        )
        after += [black] if black else []
        if binding_slot.flash:
            flash = flash_filter(
                binding_slot.flash,
                binding_slot.duration_frames,
                slot.source_start_frame - binding_slot.source_start_frame,
                slot.duration_frames,
            )
            after += [flash] if flash else []
        graph = (
            f"[0:{video['index']}]setpts=PTS-STARTPTS,fps=30:round=near,"
            f"trim=start_frame={slot.source_start_frame}:end_frame={slot.source_end_frame},"
            f"setpts=N/(30*TB),"
            + (active + "," if active else "")
            + f"{resize_filter(*scale, metadata)},"
            + ",".join(after)
            + "[v]"
        )
        args = [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-copyts",
            "-i",
            str(path),
        ]
        if original_audio:
            if audio:
                prefix = (
                    f"[0:{audio['index']}]asetpts=PTS-{video_start}/TB,"
                    "aresample=48000:async=1:first_pts=0,"
                    "aformat=sample_fmts=s16:sample_rates=48000:channel_layouts=stereo,apad,"
                )
                graph += (
                    f";{prefix}atrim=start_sample={slot.source_start_frame * 1600}:"
                    f"end_sample={slot.source_end_frame * 1600},asetpts=PTS-STARTPTS[a]"
                )
            else:
                graph += (
                    ";anullsrc=r=48000:cl=stereo,"
                    f"atrim=end_sample={slot.duration_frames * 1600},asetpts=PTS-STARTPTS[a]"
                )
        segment = directory / f"segment-{index}.mkv"
        args += [
            "-filter_complex",
            graph,
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
        ]
        args += ["-map", "[a]", "-c:a", "pcm_s16le"] if original_audio else ["-an"]
        args += [
            "-map_metadata",
            "-1",
            "-metadata:s:v:0",
            "rotate=0",
            "-frames:v",
            str(slot.duration_frames),
            "-t",
            str(slot.duration_frames / 30),
            "-fs",
            str(MAX_BYTES + 1),
            str(segment),
        ]
        run(args, directory, "sequence-segment", deadline)
        segments.append(segment)
    manifest = directory / "sequence.ffconcat"
    manifest.write_text(
        "ffconcat version 1.0\n"
        + "".join(
            f"file '{segment.name}'\nduration {slot.duration_frames / 30:.12f}\n"
            for segment, slot in zip(segments, spec.sequence.slots)
        ),
        encoding="utf-8",
    )
    assembled = directory / "assembled.mkv"
    run(
        [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            str(manifest),
            "-c",
            "copy",
            "-fs",
            str(MAX_BYTES + 1),
            str(assembled),
        ],
        directory,
        "sequence-concat",
        deadline,
    )
    for segment in segments:
        segment.unlink()
    manifest.unlink()
    sequences.validate(source["project_id"], spec.sequence, stop=stop, deadline=deadline)
    return assembled


def pipeline(source, directory, stop, deadline):
    directory.mkdir(parents=True, exist_ok=False)
    engine._control.stop = stop
    try:
        spec, path = source["spec"], source["path"]
        if footage.digest(path, stop, deadline) != spec.footage.source.media_sha256:
            raise engine.RetrievalFailure("source_changed", "Footage changed before rendering.")
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        version = (
            tool([ffmpeg, "-version"], directory, "render-version", deadline, 5, 8192)
            .decode("utf-8")
            .splitlines()[0]
        )
        if spec.sequence:
            path = assemble_sequence(source, directory, stop, deadline, ffmpeg)
        video, audio, duration = probe(path, directory, deadline)
        video_start = float(video.get("start_time", 0))
        if not math.isfinite(video_start):
            raise ValueError("Invalid video start timestamp")
        metadata = color.inspect_colors(video)
        if spec.sequence:
            # The assembled slots already share the saved canvas; do not frame them twice.
            scale_width, scale_height = video["width"], video["height"]
            width, height = scale_width, scale_height
            canvas_filter, active = "", ""
        else:
            active, (scale_width, scale_height), (width, height), canvas_filter, _ = (
                framing_choices.transform(video, spec.framing)
            )
        subtitle_filter, font_warnings = subtitle(
            spec.captions, source["project_id"], directory, width, height, deadline
        )
        # Padding follows color processing so the bars stay black; captions follow framing.
        final_filter = ",".join(part for part in (canvas_filter, subtitle_filter) if part)
        values = (
            recipe.Values(brightness=0, contrast=1, saturation=1)
            if spec.sequence
            else spec.effective
        )
        # Normalize range before eq; output is tagged limited BT.709. Autorotation is enabled.
        resize = (active + "," if active else "") + resize_filter(
            scale_width, scale_height, metadata
        )
        filters = whole_video_filter(
            resize, values, "null" if spec.sequence else grading_filter(spec, directory)
        )
        target = directory / "output.mp4"
        args = [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-copyts",
            "-i",
            str(path),
        ]
        reference_audio, reference_start = None, 0
        settings = spec.audio
        if settings.mode in {"reference", "mix"}:
            reference_path, binding, _ = audio_choices.reference_source(
                source["project_id"], stop, deadline
            )
            if binding != settings.reference:
                raise engine.RetrievalFailure(
                    "source_changed", "Reference audio changed before rendering."
                )
            reference_video, reference_audio, reference_duration = probe(
                reference_path, directory, deadline
            )
            reference_start = float(reference_video.get("start_time", 0))
            if not reference_audio or not math.isfinite(reference_start):
                raise ValueError("Reference audio is unavailable")
            if settings.reference_offset_seconds >= reference_duration:
                raise ValueError("Reference audio offset exceeds the video timeline")
            args += ["-i", str(reference_path)]
        elif settings.mode == "song":
            song_source = songs.source(source["project_id"], stop, deadline)
            if song_source["identity"] != settings.song:
                raise engine.RetrievalFailure(
                    "source_changed", "The song changed before rendering."
                )
            _, reference_audio, _ = probe(
                song_source["path"], directory, deadline, limit=songs.MAX_SECONDS + 0.1
            )
            # An audio-only file has no video stream: its start time is the audio stream's.
            reference_start = float(reference_audio.get("start_time", 0))
            if not math.isfinite(reference_start):
                raise ValueError("Invalid song start timestamp")
            args += ["-i", str(song_source["path"])]
        if settings.mode == "mix" and not audio:
            raise ValueError("Mix requires original audio")
        has_audio = settings.mode in {"reference", "mix", "song"} or (
            settings.mode == "original" and bool(audio)
        )
        custom_audio = settings.revision > 0
        graph = ""
        if spec.edit_plan:
            if spec.edit_plan.footage_frames > cuts.frames(duration, cuts.ROUND_FLOOR):
                raise ValueError("Cut plan exceeds decoded source duration")
            duration = spec.edit_plan.output_frames / 30
            graph = cut_graph(
                spec,
                video,
                audio if settings.mode in {"original", "mix"} else None,
                video_start,
                resize,
                "aorig" if custom_audio else "aout",
                grading_filter(spec, directory),
            )
            if final_filter:
                graph += f";[vout]{final_filter}[vfinal]"
            args += ["-map", "[vfinal]" if final_filter else "[vout]"]
        elif custom_audio:
            # FFmpeg 8.0 hangs at -t when a separate -vf runs beside apad→amix in -filter_complex.
            graph = f"[0:{video['index']}]{filters}" + ("," + final_filter if final_filter else "")
            graph += "[vout]"
            args += ["-map", "[vout]"]
        else:
            args += [
                "-map",
                f"0:{video['index']}",
                "-vf",
                filters + ("," + final_filter if final_filter else ""),
            ]
        if custom_audio:
            extra = audio_graph(
                spec, audio, video_start, reference_audio, reference_start, duration
            )
            if extra:
                graph += (";" if graph else "") + extra
        if graph:
            if len(graph.encode("utf-8")) > 16 * 1024:
                raise engine.RetrievalFailure("graph_limit", "Render filter graph exceeds 16 KiB.")
            args += ["-filter_complex", graph]
        args += [
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709" if color.to_bt709(metadata) else metadata.color_transfer or "bt709",
            "-colorspace",
            "bt709",
            "-color_range",
            "tv",
        ]
        if has_audio:
            args += (
                ["-map", "[aout]"]
                if spec.edit_plan or custom_audio
                else [
                    "-map",
                    f"0:{audio['index']}",
                    "-af",
                    f"asetpts=PTS-{video_start}/TB,atrim=start=0",
                ]
            )
            args += [
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-b:a",
                "128k",
            ]
        else:
            args += ["-an"]
        args += [
            "-map_metadata",
            "-1",
            "-metadata:s:v:0",
            "rotate=0",
            "-t",
            str(duration),
            "-movflags",
            "+faststart",
            "-fs",
            str(MAX_BYTES + 1),
            str(target),
        ]
        tool(args, directory, "render-encode", deadline)
        if not 0 < target.stat().st_size <= MAX_BYTES:
            raise engine.RetrievalFailure(
                "output_limit", "Rendered video exceeds the 100 MiB output limit."
            )
        rendered, rendered_audio, rendered_duration = probe(target, directory, deadline)
        if (
            rendered.get("codec_name") != "h264"
            or rendered.get("pix_fmt") != "yuv420p"
            or (rendered["width"], rendered["height"]) != (width, height)
            or rendered.get("sample_aspect_ratio") != "1:1"
            or Fraction(rendered["avg_frame_rate"]) != 30
            or bool(rendered_audio) != has_audio
            or (rendered_audio and rendered_audio.get("codec_name") != "aac")
            or abs(rendered_duration - duration) > 2 / 30
        ):
            raise ValueError("Output stream verification failed")
        raw = tool(
            [
                ffmpeg,
                "-v",
                "error",
                "-nostdin",
                "-xerror",
                "-protocol_whitelist",
                "file",
                "-i",
                str(target),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-c:v",
                "rawvideo",
                "-c:a",
                "pcm_s16le",
                "-f",
                "framehash",
                "-hash",
                "sha256",
                "-",
            ],
            directory,
            "render-decode",
            deadline,
            limit=2 * 1024 * 1024,
        )
        frames, samples = decode_counts(raw, has_audio)
        if spec.sequence and frames != spec.sequence.output_frames:
            raise ValueError("Incomplete sequence frames")
        if spec.edit_plan and frames != spec.edit_plan.output_frames:
            raise ValueError("Incomplete cut frames")
        if abs(frames / 30 - rendered_duration) > 1 / 30:
            raise ValueError("Incomplete decoded video")
        if rendered_audio:
            audio_duration = float(rendered_audio["duration"])
            if (
                not math.isfinite(audio_duration)
                or not 0 < audio_duration <= duration + 0.1
                or abs(samples / 48000 - audio_duration) > 2 * 1024 / 48000
                or (
                    settings.mode in {"reference", "mix", "song"}
                    and abs(audio_duration - duration) > 2 * 1024 / 48000
                )
            ):
                raise ValueError("Incomplete decoded audio")
        digest = color.digest(target, stop, deadline, max_bytes=MAX_BYTES)
        return target, Output(
            output_id=directory.name,
            spec=spec,
            size_bytes=target.stat().st_size,
            sha256=digest,
            width=width,
            height=height,
            duration_seconds=rendered_duration,
            has_audio=has_audio,
            decoded_frames=frames,
            decoded_audio_samples=samples,
            font_warnings=font_warnings,
            ffmpeg_version=version,
            created_at=projects.now(),
        )
    except engine.ProcessCleanupError:
        raise engine.RetrievalFailure(
            "cleanup_failure",
            "Owned rendering processes could not be confirmed stopped; staging retained.",
            cleanup_safe=False,
        ) from None
    except engine.ProbeInterrupted:
        raise engine.RetrievalFailure("interrupted", "Rendering was interrupted.") from None
    except engine.SizeLimit:
        raise engine.RetrievalFailure(
            "staging_limit", "Rendering exceeded the 120 MiB staging watchdog."
        ) from None
    except engine.ToolOutputError:
        raise engine.RetrievalFailure(
            "tool_output_limit", "Rendering tool output exceeded its capture limit."
        ) from None
    except (ValueError, KeyError, StopIteration, TypeError, ZeroDivisionError):
        raise engine.RetrievalFailure(
            "render_invalid", "Rendered media or source metadata could not be verified."
        ) from None
    finally:
        engine._control.stop = None


def commit(project_id, operation_id, path, output, stop, deadline):
    color.guard(stop, deadline)
    # An edit can make this revision outdated; source/analysis bindings must still match.
    if projects.is_song(project_id):
        if footage.source(project_id, stop, deadline)["identity"] != output.spec.footage.source:
            raise engine.RetrievalFailure("source_changed", "Footage changed before publication.")
    elif not output.spec.grading or output.spec.grading.settings.mode == "basic":
        _, _, reference, clip = recipe.bindings(project_id, stop=stop, deadline=deadline)
        if reference != output.spec.reference or clip != output.spec.footage:
            raise engine.RetrievalFailure(
                "source_changed", "Render sources changed before publication."
            )
    elif footage.source(project_id, stop, deadline)["identity"] != output.spec.footage.source:
        raise engine.RetrievalFailure("source_changed", "Footage changed before publication.")
    if output.spec.grading:
        for match in output.spec.grading.matches:
            grading_choices.validate(project_id, match, stop, deadline)
    if output.spec.sequence:
        sequences.validate(project_id, output.spec.sequence, stop=stop, deadline=deadline)
        current = sequences.read(project_id)
        if current.status != "ready" or current.sequence != output.spec.sequence:
            raise engine.RetrievalFailure(
                "sequence_changed",
                "Sequence changed before publication. Render the saved revision again.",
            )
    if output.spec.edit_plan:
        _, binding, source, _ = cuts.bindings(project_id, stop=stop, deadline=deadline)
        if binding != output.spec.edit_plan.pacing or source != output.spec.edit_plan.footage:
            raise engine.RetrievalFailure(
                "source_changed", "Cut plan sources changed before publication."
            )
    if output.spec.audio.reference:
        _, binding, _ = audio_choices.reference_source(project_id, stop, deadline)
        if binding != output.spec.audio.reference:
            raise engine.RetrievalFailure(
                "source_changed", "Reference audio changed before publication."
            )
    if output.spec.audio.song:
        if songs.source(project_id, stop, deadline)["identity"] != output.spec.audio.song:
            raise engine.RetrievalFailure("source_changed", "The song changed before publication.")
    target = destination(project_id, output.output_id)
    if output.spec.captions.enabled:
        font_assets.validate_track(
            project_id,
            output.spec.captions,
            stop=stop,
            deadline=deadline,
        )
        binding = caption_tracks.timeline(
            project_id,
            "sequence" if output.spec.sequence else "cuts" if output.spec.edit_plan else "whole",
            stop=stop,
            deadline=deadline,
        )
        if binding != output.spec.captions.timeline:
            raise engine.RetrievalFailure(
                "source_changed", "Caption timeline changed before publication."
            )
    with projects.database() as connection:
        project = projects.row_project(connection, project_id)
        row = connection.execute(
            "SELECT * FROM render_operations WHERE project_id=?", (project_id,)
        ).fetchone()
        if (
            project["status"] != "active"
            or not row
            or row["state"] != "running"
            or row["operation_id"] != operation_id
            or Spec.model_validate_json(row["spec"]) != output.spec
        ):
            raise engine.RetrievalFailure("interrupted", "Render operation is no longer current.")
        if output.spec.sequence:
            saved = connection.execute(
                "SELECT sequence FROM sequences WHERE project_id=?", (project_id,)
            ).fetchone()
            if (
                not saved
                or sequences.Sequence.model_validate_json(saved[0]) != output.spec.sequence
            ):
                raise engine.RetrievalFailure(
                    "sequence_changed", "Sequence changed before publication."
                )
        old = connection.execute(
            "SELECT * FROM render_outputs WHERE project_id=?", (project_id,)
        ).fetchone()
        path.replace(target)
        clean_stage(operation_id)
        color.guard(stop, deadline)
        connection.execute(
            "INSERT INTO render_outputs(project_id,output_id,metadata) VALUES (?,?,?) "
            "ON CONFLICT(project_id) DO UPDATE SET output_id=excluded.output_id,"
            "metadata=excluded.metadata",
            (project_id, str(output.output_id), output.model_dump_json()),
        )
        connection.execute(
            "UPDATE render_operations SET state='ready',finished_at=?,failure_code=NULL,"
            "message=NULL WHERE project_id=? AND operation_id=?",
            (projects.now(), project_id, operation_id),
        )
        connection.execute(
            "UPDATE projects SET updated_at=? WHERE id=?", (projects.now(), project_id)
        )
    if old:
        try:
            destination(project_id, old["output_id"]).unlink(missing_ok=True)
        except OSError:
            # The project lock hides publication until replacement cleanup completes.
            # Preserve the previous completed output when its removal fails.
            with projects.database() as connection:
                connection.execute(
                    "UPDATE render_outputs SET output_id=?,metadata=? WHERE project_id=?",
                    (old["output_id"], old["metadata"], project_id),
                )
                connection.execute(
                    "UPDATE render_operations SET state='failed',"
                    "failure_code='cleanup_failure',message=? "
                    "WHERE project_id=? AND operation_id=?",
                    (
                        "Previous render cleanup failed; replacement was not published.",
                        project_id,
                        operation_id,
                    ),
                )
            raise ReferenceError(
                500,
                "cleanup_failure",
                "Previous render could not be removed; replacement was not published.",
            ) from None


def compensate(project_id, operation_id):
    with projects.database() as connection:
        row = connection.execute(
            "SELECT output_id FROM render_outputs WHERE project_id=?", (project_id,)
        ).fetchone()
    if not row or row[0] != operation_id:
        destination(project_id, operation_id).unlink(missing_ok=True)


def prepare_delete(project_id):
    with projects.database() as connection:
        row = connection.execute(
            "SELECT * FROM render_operations WHERE project_id=?", (project_id,)
        ).fetchone()
    if row:
        if not row["cleanup_safe"]:
            raise ReferenceError(
                500,
                "cleanup_failure",
                "Unconfirmed rendering processes require manual review; files retained.",
            )
        clean_stage(row["operation_id"])
        compensate(project_id, row["operation_id"])


def recover():
    root = projects.DATA_DIR / STAGING
    root.mkdir(exist_ok=True)
    with projects.database() as connection:
        rows = connection.execute("SELECT * FROM render_operations").fetchall()
    for row in rows:
        if row["state"] == "running":
            fail_operation(
                row["project_id"],
                row["operation_id"],
                engine.RetrievalFailure(
                    "interrupted", "Rendering was interrupted. Retry explicitly."
                ),
            )
        if row["cleanup_safe"]:
            prepare_delete(row["project_id"])
    owned = {row["operation_id"] for row in rows}
    for path in root.iterdir():
        try:
            projects.identifier(path.name)
        except ReferenceError:
            continue
        if path.name not in owned:
            clean_stage(path.name)
    with projects.database() as connection:
        outputs = {
            destination(row["project_id"], row["output_id"])
            for row in connection.execute("SELECT * FROM render_outputs")
        }
    for path in (projects.DATA_DIR / "projects").glob("*/render-*.mp4"):
        if re.fullmatch(r"render-[0-9a-f]{32}\.mp4", path.name) and path not in outputs:
            path.unlink()
