"""Explicit, frame-grid multi-source sequences. No automatic footage selection."""

import json
import uuid
from decimal import ROUND_FLOOR
from typing import Annotated, Literal

from pydantic import Field, model_serializer, model_validator

import beats
import clip_library
import color_analysis as color
import color_recipe as recipe
import edit_plan
import pacing_analysis
import projects
import songs
from references import ReferenceError

# v2: slots from schema-2 pacing (every detected cut), short pieces merged, on-beat cuts snapped
# to the output's music (docs/BEAT_SYNC.md).
ALGORITHM = "reference-slots-30fps-v2"
# Song projects: cuts on the song's beats in a cutting style, widened past 60 slots, with a
# split intro and a fixed grid for songs without a clear beat (v1: every 2nd beat only).
SONG_ALGORITHM = "song-beats-30fps-v2"
Style = Literal["every_1", "every_2", "every_4", "strong", "energy"]
MinShot = Annotated[int, Field(ge=beats.MIN_SLOT_FRAMES, le=90, strict=True)]


class Music(color.Schema):
    """What the slot cuts were synced to when they were generated."""

    mode: Literal["original", "reference", "mix", "mute", "song"]
    offset_seconds: float = Field(ge=0, le=120, allow_inf_nan=False)
    clear_beats: bool
    moved_cuts: int = Field(ge=0, le=60, strict=True)
    # Song slots only. `every_beats` is the beats per cut of an every-N style after widening.
    every_beats: int | None = Field(default=None, ge=1, le=1000, strict=True)
    style: Style | None = None  # None in v1 song sequences, which cut every 2nd beat.
    min_shot_frames: MinShot | None = None
    widened: int | None = Field(default=None, ge=1, le=1000, strict=True)  # Steps doubled by.
    intro_slots: int | None = Field(default=None, ge=0, le=60, strict=True)  # Split from intro.
    fallback_seconds: float | None = Field(default=None, gt=0, le=60, allow_inf_nan=False)

    @model_serializer(mode="wrap")
    def unset_song_fields(self, handler):
        """Leave out unset cutting-style fields, so reference and v1 slots serialize as before."""
        data = handler(self)
        for key in ("style", "min_shot_frames", "widened", "intro_slots", "fallback_seconds"):
            if data.get(key) is None:
                data.pop(key, None)
        return data


class Assignment(color.Schema):
    id: uuid.UUID
    duration_frames: int = Field(ge=1, le=3600, strict=True)
    clip_id: uuid.UUID | None = None
    source_start_frame: int = Field(default=0, ge=0, le=3600, strict=True)
    reference_start_frame: int | None = Field(default=None, ge=0, le=3599, strict=True)
    reference_end_frame: int | None = Field(default=None, ge=1, le=3600, strict=True)

    @model_validator(mode="after")
    def reference_interval(self):
        if (self.reference_start_frame is None) != (self.reference_end_frame is None):
            raise ValueError("Provide both reference interval boundaries, or neither.")
        if (
            self.reference_start_frame is not None
            and self.reference_start_frame >= self.reference_end_frame
        ):
            raise ValueError("Reference interval must have positive duration.")
        return self


class Slot(Assignment):
    source_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_end_frame: int = Field(ge=1, le=7200, strict=True)
    output_start_frame: int = Field(ge=0, le=3600, strict=True)
    output_end_frame: int = Field(ge=1, le=3600, strict=True)
    # A reference flash over the slot's last frames, before the next slot's cut.
    flash: pacing_analysis.Flash | None = None
    # Reference blurs over the slot's first frames, after its cut, and last ones, before the next.
    blur_in: pacing_analysis.Blur | None = None
    blur_out: pacing_analysis.Blur | None = None
    # Plain black over the slot's first or last frames; its footage plays on unseen underneath.
    black_in: int | None = Field(default=None, ge=1, le=3600, strict=True)
    black_out: int | None = Field(default=None, ge=1, le=3600, strict=True)

    @property
    def visible_reference(self):
        """(start, end) of the reference range without its black: what footage is matched to."""
        return (
            self.reference_start_frame + (self.black_in or 0),
            self.reference_end_frame - (self.black_out or 0),
        )

    @model_serializer(mode="wrap")
    def unset_effects(self, handler):
        """Leave out unset effects, so slots without them serialize as before."""
        data = handler(self)
        for name in ("flash", "blur_in", "blur_out", "black_in", "black_out"):
            if data.get(name) is None:
                data.pop(name, None)
        return data

    @model_validator(mode="after")
    def coherent(self):
        if (
            self.source_end_frame != self.source_start_frame + self.duration_frames
            or self.output_end_frame != self.output_start_frame + self.duration_frames
        ):
            raise ValueError("Slot boundaries must match their duration.")
        if (self.clip_id is None) != (self.source_hash is None):
            raise ValueError("Assigned clips require a source hash.")
        if self.flash and self.flash.frames > self.duration_frames:
            raise ValueError("A flash must fit in its slot.")
        blurred = sum(blur.frames for blur in (self.blur_in, self.blur_out) if blur)
        if blurred > self.duration_frames:
            raise ValueError("Blurs must fit in their slot.")
        if (self.black_in or 0) + (self.black_out or 0) >= self.duration_frames:
            raise ValueError("A slot cannot be all black.")
        return self


class Sequence(color.Schema):
    schema_version: Literal[1, 2] = 2
    algorithm_version: Literal[
        "reference-slots-30fps-v1",
        "reference-slots-30fps-v2",
        "song-beats-30fps-v1",
        "song-beats-30fps-v2",
    ] = ALGORITHM
    revision: int = Field(ge=1, strict=True)
    # Reference projects follow the reference's pacing; song projects the song's beats.
    pacing: recipe.ReferenceBinding | None = None
    song: songs.Binding | None = None
    music: Music | None = None
    slots: list[Slot] = Field(min_length=1, max_length=60)
    output_frames: int = Field(ge=1, le=3600, strict=True)
    created_at: str
    updated_at: str

    @model_validator(mode="after")
    def contiguous(self):
        if (self.pacing is None) == (self.song is None):
            raise ValueError("Slots follow either reference pacing or a song.")
        cursor = 0
        ids = set()
        for slot in self.slots:
            if slot.id in ids or slot.output_start_frame != cursor:
                raise ValueError("Slots need unique IDs and contiguous output boundaries.")
            ids.add(slot.id)
            cursor = slot.output_end_frame
        if cursor != self.output_frames:
            raise ValueError("Sequence duration does not match its slots.")
        return self


class Result(color.Schema):
    status: Literal["empty", "incomplete", "ready", "stale"]
    sequence: Sequence | None = None
    message: str | None = None


class Generate(color.Schema):
    expected_revision: int = Field(ge=0, strict=True)
    replace: bool = False
    # Generation's requested audio, which it saves only after the slots; else the saved mode.
    audio_mode: Literal["original", "reference", "mix", "mute", "song"] | None = None
    # Song projects only; omitted, the last sequence's style and minimum shot length are kept.
    style: Style | None = None
    min_shot_frames: MinShot | None = None


class Save(color.Schema):
    expected_revision: int = Field(ge=1, strict=True)
    slots: list[Assignment] = Field(min_length=1, max_length=60)


def record(project_id):
    projects.get_project(project_id)
    with projects.database() as db:
        return db.execute("SELECT * FROM sequences WHERE project_id=?", (project_id,)).fetchone()


def pacing_binding(project_id):
    result = pacing_analysis.get_operation(project_id, True)
    if result.status != "ready" or not result.blueprint:
        raise ReferenceError(
            409, "pacing_required", "Analyze the retained reference's pacing first."
        )
    blueprint = result.blueprint
    return blueprint, recipe.ReferenceBinding(
        operation_id=result.operation_id,
        source=blueprint.source,
        schema_version=blueprint.schema_version,
        algorithm_version=blueprint.algorithm_version,
        analyzed_at=blueprint.analyzed_at,
    )


def current(project_id, sequence):
    """Raise 409 unless the slots' reference pacing or song beats are still the saved ones.

    Returns the reference's length in frames, 0 for a song (its slots have no reference interval).
    """
    if sequence.song:
        if songs.binding(project_id)[1] != sequence.song:
            raise ReferenceError(
                409, "sequence_stale", "The song or its beats changed. Regenerate slots explicitly."
            )
        return 0
    blueprint, binding = pacing_binding(project_id)
    if binding != sequence.pacing:
        raise ReferenceError(
            409, "sequence_stale", "Reference pacing changed. Regenerate slots explicitly."
        )
    return edit_plan.frames(blueprint.duration_seconds)


def validate(project_id, sequence, *, stop=None, deadline=None):
    reference_frames = current(project_id, sequence)
    sources = {}
    for slot in sequence.slots:
        if slot.reference_end_frame is not None and slot.reference_end_frame > reference_frames:
            raise ReferenceError(
                422,
                "reference_interval_invalid",
                "Reference interval exceeds retained reference duration.",
            )
        if slot.clip_id is None:
            continue
        if slot.clip_id not in sources:
            sources[slot.clip_id] = clip_library.source(
                project_id, slot.clip_id, stop=stop, deadline=deadline
            )
        _, clip = sources[slot.clip_id]
        if clip.sha256 != slot.source_hash:
            raise ReferenceError(
                409,
                "sequence_stale",
                "An assigned clip changed. Replace its assignment explicitly.",
            )
        if slot.source_end_frame > edit_plan.frames(clip.metadata.duration_seconds, ROUND_FLOOR):
            raise ReferenceError(
                422,
                "range_too_short",
                "The source cannot supply the full slot. Choose another start, "
                "shorten the slot, or replace its clip.",
            )
    return sources


def read(project_id):
    row = record(project_id)
    if not row:
        return Result(status="empty")
    sequence = Sequence.model_validate_json(row["sequence"])
    try:
        validate(project_id, sequence)
    except ReferenceError as exc:
        return Result(status="stale", sequence=sequence, message=exc.message)
    ready = all(s.clip_id for s in sequence.slots)
    return Result(
        status="ready" if ready else "incomplete",
        sequence=sequence,
        message=None if ready else "Assign a source clip to every slot before rendering.",
    )


def check(row, expected):
    if (row["revision"] if row else 0) != expected:
        raise ReferenceError(
            409,
            "revision_conflict",
            "Sequence changed elsewhere. Reload explicitly; your unsaved draft is retained.",
        )


def write(project_id, sequence, expected):
    with projects.database() as db:
        project = projects.row_project(db, project_id)
        if project["status"] != "active":
            raise ReferenceError(409, "project_deleting", "Retry deletion first.")
        row = db.execute(
            "SELECT revision FROM sequences WHERE project_id=?", (project_id,)
        ).fetchone()
        check(row, expected)
        db.execute(
            "INSERT INTO sequences VALUES(?,?,?) ON CONFLICT(project_id) DO UPDATE SET "
            "revision=excluded.revision,sequence=excluded.sequence",
            (project_id, sequence.revision, sequence.model_dump_json()),
        )
        prune_slot_colors(db, project_id, [slot.id for slot in sequence.slots])
        db.execute("UPDATE projects SET updated_at=? WHERE id=?", (projects.now(), project_id))


def prune_slot_colors(db, project_id, slot_ids):
    """Drop colour matches, controls and shot-slot choices for slots no longer in the sequence.

    Slot ids change on every regeneration, so without this the matches (and the colour panel's
    response) grow with each one. Saved colour settings get a new revision only when they lose an
    entry. `grading` imports this module, so this works on its tables directly.
    """
    keep = {f"slot:{id}" for id in slot_ids}
    keys = db.execute(
        "SELECT key FROM color_matches WHERE project_id=? AND key LIKE 'slot:%'", (project_id,)
    ).fetchall()
    db.executemany(
        "DELETE FROM color_matches WHERE project_id=? AND key=?",
        [(project_id, key) for (key,) in keys if key not in keep],
    )
    row = db.execute(
        "SELECT revision, settings FROM grading_settings WHERE project_id=?", (project_id,)
    ).fetchone()
    if not row:
        return
    settings = json.loads(row[1])
    controls = {
        key: value
        for key, value in settings.get("controls", {}).items()
        if not key.startswith("slot:") or key in keep
    }
    shots = [id for id in settings.get("shot_slots", []) if f"slot:{id}" in keep]
    if controls == settings.get("controls", {}) and shots == settings.get("shot_slots", []):
        return
    revision = row[0] + 1
    settings |= {"controls": controls, "shot_slots": shots, "revision": revision}
    settings["updated_at"] = projects.now()
    db.execute(
        "UPDATE grading_settings SET revision=?, settings=? WHERE project_id=?",
        (revision, json.dumps(settings), project_id),
    )


def prune_stale_slot_colors():
    """Startup cleanup for colour matches left by regenerations before pruning existed."""
    with projects.database() as db:
        for (project_id,) in db.execute("SELECT id FROM projects").fetchall():
            row = db.execute(
                "SELECT sequence FROM sequences WHERE project_id=?", (project_id,)
            ).fetchone()
            slots = json.loads(row[0])["slots"] if row else []
            prune_slot_colors(db, project_id, [slot["id"] for slot in slots])


def music(project_id):
    """(audio mode, reference offset seconds) of the saved audio choice."""
    import audio_settings  # Imports modules that import this one.

    settings = audio_settings.read(project_id).settings
    return settings.mode, settings.reference_offset_seconds


def reference_slots(blueprint, mode, offset):
    """(unassigned slots, Music, output frames) of a pacing blueprint for the output's audio."""
    # Skipping a cut that found its transition a second time joins the shots around it.
    lengths = []
    for shot in blueprint.shots:
        if shot.start_seconds in blueprint.double_cut_timestamps:
            lengths[-1] += shot.duration_seconds
        else:
            lengths.append(shot.duration_seconds)
    segments, _, _, total = edit_plan.ranges(
        lengths,
        blueprint.duration_seconds,
        blueprint.duration_seconds,
    )
    cuts = [s.output_start_frame for s in segments[1:]]
    # A flash's cuts become one, where the next shot starts; the flash ends the slot before it.
    flashes = {}
    for event in blueprint.flashes:
        end = event.start_frame + event.frames
        if end >= total:
            continue
        near = pacing_analysis.SAME_CUT_FRAMES
        cuts = [c for c in cuts if not event.start_frame - near <= c <= end + near] + [end]
        flashes[end] = pacing_analysis.Flash(**event.model_dump(include={"type", "frames", "peak"}))
    cuts, black_in, black_out = black_cuts(blueprint.blacks, sorted(set(cuts)), flashes, total)
    # A 1-2 frame piece is a flash or detector jitter, not a shot: it joins the previous slot.
    # Montage shots of 3+ frames are the reference's rhythm and stay.
    cuts = [c for c, after in zip(cuts, [*cuts[1:], total]) if after - c >= beats.MIN_SLOT_FRAMES]
    if cuts and cuts[0] < beats.MIN_SLOT_FRAMES:
        cuts.pop(0)  # A short first piece joins the next slot instead.
    # A blur belongs to the slot cut that stands for its reference cut; a flash there wins.
    blurs = {}
    for event in blueprint.blurs:
        near = [c for c in cuts if abs(c - event.cut_frame) <= pacing_analysis.SAME_CUT_FRAMES]
        if near and near[0] not in flashes:
            blurs[near[0]] = event
    rhythm = getattr(blueprint, "rhythm", None)
    clear = bool(rhythm and rhythm.clear)
    moved = 0
    if clear and mode in {"reference", "mix"}:
        # The output plays reference audio from `offset`: its beats sit `offset` earlier.
        heard = [b - offset for b in rhythm.beats if b >= offset]
        snapped, moved = beats.snap(cuts, rhythm.beats, heard, total)
        flashes = {new: flashes[old] for old, new in zip(cuts, snapped) if old in flashes}
        blurs = {new: blurs[old] for old, new in zip(cuts, snapped) if old in blurs}
        moves = dict(zip(cuts, snapped))
        black_out = {moves.get(end, end): count for end, count in black_out.items()}
        cuts = snapped
    edges = [0, *cuts, total]
    slots = [
        Slot(
            id=uuid.uuid4(),
            duration_frames=end - start,
            source_start_frame=0,
            reference_start_frame=start,
            reference_end_frame=end,
            source_end_frame=end - start,
            output_start_frame=start,
            output_end_frame=end,
            flash=fitted(flashes.get(end), end - start),
            **fitted_blurs(
                blur(blurs.get(start), "after"), blur(blurs.get(end), "before"), end - start
            ),
            **fitted_blacks(0 if start else black_in, black_out.get(end), end - start),
        )
        for start, end in zip(edges, edges[1:])
    ]
    synced = Music(mode=mode, offset_seconds=offset, clear_beats=clear, moved_cuts=moved)
    return slots, synced, total


def black_cuts(events, cuts, flashes, total):
    """(slot cuts, black frames the first slot starts with, {slot end: black frames before it}).

    Black ends the slot before it, so its cuts become one, where the next shot starts; black at
    the start stays on the first slot. The cut is added when fading hid it from the detectors.
    """
    near, opening, closing = pacing_analysis.SAME_CUT_FRAMES, 0, {}
    ranges = []
    for event in events:
        start, end = event.start_frame, min(event.start_frame + event.frames, total)
        if ranges and start - ranges[-1][1] <= near:
            start = ranges.pop()[0]
        # A 1-2 frame piece at either end is not a shot.
        start = start if start > near else 0
        ranges.append((start, end if total - end > near else total))
    for start, end in ranges:
        if start >= end or (not start and end == total):
            continue  # Past the last whole frame, or a black video.
        inside = [cut for cut in cuts if start - near <= cut <= end + near]
        # A flash right after the black ends the same slot, over the black.
        after = [
            cut for cut in inside if cut in flashes and cut - flashes[cut].frames >= end - near
        ]
        cut = after[-1] if after else end
        if start and end < total and not inside and len(cuts) >= 59:
            continue  # The cut would make a 61st slot.
        cuts = [cut for cut in cuts if cut not in inside]
        if not start:
            opening = end
            continue
        if end < total:
            cuts = sorted([*cuts, cut])
        closing[cut] = cut - start
    return cuts, opening, closing


def generate(project_id, request):
    row = record(project_id)
    check(row, request.expected_revision)
    if row and not request.replace:
        raise ReferenceError(
            409, "sequence_exists", "Confirm regeneration before replacing saved slots and edits."
        )
    if projects.is_song(project_id):
        return generate_song(project_id, request, row)
    if request.style or request.min_shot_frames:
        raise ReferenceError(409, "reference_project", "Cutting styles are for song projects.")
    blueprint, binding = pacing_binding(project_id)
    mode, offset = music(project_id)
    slots, synced, total = reference_slots(blueprint, request.audio_mode or mode, offset)
    previous = Sequence.model_validate_json(row["sequence"]) if row else None
    timestamp = projects.now()
    sequence = Sequence(
        revision=request.expected_revision + 1,
        pacing=binding,
        music=synced,
        output_frames=total,
        slots=slots,
        created_at=previous.created_at if previous else timestamp,
        updated_at=timestamp,
    )
    write(project_id, sequence, request.expected_revision)
    return read(project_id)


def fitted(effect, duration):
    """The flash or blur, shortened to `duration` frames when beat snapping shortened its slot."""
    if effect and effect.frames > duration:
        return effect.model_copy(update={"frames": duration}) if duration else None
    return effect


def blur(event, side):
    """The slot blur for the "before" or "after" side of a reference blur, if there is one."""
    return event and pacing_analysis.Blur(frames=getattr(event, side), strength=event.strength)


def fitted_blurs(blur_in, blur_out, duration):
    """Both blurs of a slot of `duration` frames; the first keeps its frames when they collide."""
    blur_in = fitted(blur_in, duration)
    left = duration - (blur_in.frames if blur_in else 0)
    return {"blur_in": blur_in, "blur_out": fitted(blur_out, left)}


def fitted_blacks(black_in, black_out, duration):
    """A slot's black, shortened so that a slot of `duration` frames still shows its footage."""
    left = max(0, duration - beats.MIN_SLOT_FRAMES)
    black_in = min(black_in or 0, left)
    black_out = min(black_out or 0, left - black_in)
    return {"black_in": black_in or None, "black_out": black_out or None}


def deal(project_id, lengths):
    """(clip, start frame) per slot length: clips in turn, each continuing where it stopped.

    A clip too short for a slot is skipped for it; a slot no clip can fill stays unassigned.
    shortcut: round-robin, not matched to the music; smart clip picking is a later step.
    """
    library = [c for c in clip_library.read(project_id).clips if c.available]
    frames = {c.id: edit_plan.frames(c.metadata.duration_seconds, ROUND_FLOOR) for c in library}
    position = dict.fromkeys(frames, 0)
    turn, dealt = 0, []
    for length in lengths:
        choice = None
        for k in range(len(library)):
            clip = library[(turn + k) % len(library)]
            if frames[clip.id] >= length:
                start = position[clip.id] if position[clip.id] + length <= frames[clip.id] else 0
                position[clip.id] = start + length
                turn = (turn + k + 1) % len(library)
                choice = (clip, start)
                break
        dealt.append(choice)
    return dealt


def generate_song(project_id, request, row):
    blueprint, binding = songs.binding(project_id)
    rhythm = blueprint.rhythm
    previous = Sequence.model_validate_json(row["sequence"]) if row else None
    kept = previous.music if previous and previous.music else None
    style = request.style or (kept and kept.style) or "every_2"
    min_shot = request.min_shot_frames or (kept and kept.min_shot_frames) or beats.MIN_SLOT_FRAMES
    features = blueprint.features and (blueprint.features.accent, blueprint.features.energy)
    if style in {"strong", "energy"} and rhythm.beats and not features:
        raise ReferenceError(
            409, "rhythm_outdated", "Find the song's beats again to use this cutting style."
        )
    song = songs.read(project_id).song
    # The song is the output audio, so its window (first 120 s, or the trim) sets the length and
    # the cuts need no snap.
    start, end = songs.window(song)
    total = min(edit_plan.frames(end - start, ROUND_FLOOR), 3600)
    cuts, widen, intro, fallback = beats.song_cuts(rhythm, total, style, min_shot, features)
    every = int(style[6:]) * widen if style.startswith("every_") and not fallback else None
    edges = [0, *cuts, total]
    lengths = [end - start for start, end in zip(edges, edges[1:])]
    timestamp = projects.now()
    slots = []
    for start, length, dealt in zip(edges, lengths, deal(project_id, lengths)):
        clip, source_start = dealt or (None, 0)
        slots.append(
            Slot(
                id=uuid.uuid4(),
                duration_frames=length,
                clip_id=clip.id if clip else None,
                source_hash=clip.sha256 if clip else None,
                source_start_frame=source_start,
                source_end_frame=source_start + length,
                output_start_frame=start,
                output_end_frame=start + length,
            )
        )
    sequence = Sequence(
        algorithm_version=SONG_ALGORITHM,
        revision=request.expected_revision + 1,
        song=binding,
        music=Music(
            mode="song",
            offset_seconds=0,
            clear_beats=rhythm.clear,
            moved_cuts=0,
            every_beats=every,
            style=style,
            min_shot_frames=min_shot,
            widened=widen,
            intro_slots=intro,
            fallback_seconds=fallback,
        ),
        output_frames=total,
        slots=slots,
        created_at=previous.created_at if previous else timestamp,
        updated_at=timestamp,
    )
    write(project_id, sequence, request.expected_revision)
    return read(project_id)


def save(project_id, request):
    row = record(project_id)
    check(row, request.expected_revision)
    if not row:
        raise ReferenceError(409, "sequence_required", "Create slots from reference pacing first.")
    previous = Sequence.model_validate_json(row["sequence"])
    current(project_id, previous)
    if (
        len({s.id for s in request.slots}) != len(request.slots)
        or sum(s.duration_frames for s in request.slots) > 3600
    ):
        raise ReferenceError(
            422, "invalid_sequence", "Use unique slots totaling at most 120 seconds."
        )
    slots, cursor = [], 0
    sources = {}
    for assignment in request.slots:
        # Legacy clients omit these fields; preserve provenance by stable slot ID, never index.
        old = next((s for s in previous.slots if s.id == assignment.id), None)
        if (
            old
            and not {"reference_start_frame", "reference_end_frame"} & assignment.model_fields_set
        ):
            assignment = assignment.model_copy(
                update={
                    "reference_start_frame": old.reference_start_frame,
                    "reference_end_frame": old.reference_end_frame,
                }
            )
        source_hash = None
        if assignment.clip_id:
            if assignment.clip_id not in sources:
                sources[assignment.clip_id] = clip_library.source(project_id, assignment.clip_id)[1]
            source_hash = sources[assignment.clip_id].sha256
        slots.append(
            Slot(
                **assignment.model_dump(),
                flash=fitted(old.flash, assignment.duration_frames) if old else None,
                **(
                    fitted_blurs(old.blur_in, old.blur_out, assignment.duration_frames)
                    | fitted_blacks(old.black_in, old.black_out, assignment.duration_frames)
                    if old
                    else {}
                ),
                source_hash=source_hash,
                source_end_frame=assignment.source_start_frame + assignment.duration_frames,
                output_start_frame=cursor,
                output_end_frame=cursor + assignment.duration_frames,
            )
        )
        cursor += assignment.duration_frames
    try:
        sequence = Sequence(
            **(
                previous.model_dump()
                | {
                    "slots": slots,
                    "output_frames": cursor,
                    "revision": request.expected_revision + 1,
                    "updated_at": projects.now(),
                }
            )
        )
    except ValueError:
        raise ReferenceError(
            422, "invalid_sequence", "Use unique slots totaling at most 120 seconds."
        ) from None
    validate(project_id, sequence)
    write(project_id, sequence, request.expected_revision)
    return read(project_id)
