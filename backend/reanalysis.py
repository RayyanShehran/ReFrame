"""Measure a finished reference pacing again and swap it in without losing the user's work.

Camera motion is measured per pacing shot, so a project that has it gets it measured again for the
new shots and saved with them.

The saved analysis stays in use, untouched, until one transaction replaces it: a run lives only
in memory and its staging folder, so a failure or a restart leaves the project as it was.
"""

import logging
import time
import uuid
from typing import Literal

from pydantic import Field

import camera_motion
import clip_library
import color_analysis as color
import color_recipe as recipe
import edit_plan
import framing
import pacing_analysis as pacing
import projects
import reference_engine as engine
import sequence as sequences
from references import ReferenceError

TOTAL_SECONDS = pacing.TOTAL_SECONDS + camera_motion.TOTAL_SECONDS
STAGES = ("Finding cuts, flashes and blurs", "Measuring camera motion")
logger = logging.getLogger(__name__)
staging, clean_stage, compensate = pacing.staging, pacing.clean_stage, pacing.compensate


class Summary(color.Schema):
    """What the new analysis found, and what it did to the saved slots and settings."""

    changed: bool  # False: the same measurement, so nothing at all was written.
    flashes: int
    blurs: int
    kept_slots: int = 0
    changed_slots: int = 0
    # Slot numbers in the new sequence whose footage the user must choose.
    needs_footage: list[int] = Field(default_factory=list, max_length=60)
    # One plain sentence for each thing that was reset or needs a look.
    notes: list[str] = Field(default_factory=list, max_length=10)


class Operation(color.Schema):
    operation_id: str | None = None
    status: Literal["idle", "running", "ready", "failed"] = "idle"
    stage: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    failure_code: str | None = None
    message: str | None = None
    summary: Summary | None = None


# Each project's last run, on purpose not in SQLite: a restart forgets it and nothing else changed.
runs: dict[str, Operation] = {}


def get_operation(project_id, require_active=False):
    projects.identifier(project_id)
    with projects.database() as db:
        project = projects.row_project(db, project_id)
    if require_active and project["status"] != "active":
        raise ReferenceError(409, "project_deleting", "Retry project deletion first.")
    return runs.get(project_id, Operation())


def begin_operation(project_id):
    current = get_operation(project_id, True)
    if current.status == "running":
        return current, None
    if projects.is_song(project_id):
        raise ReferenceError(
            409, "song_project", "Song projects have no reference. Find the beats again instead."
        )
    if pacing.get_operation(project_id, True).status != "ready":
        raise ReferenceError(409, "pacing_not_ready", "Analyze the reference's pacing first.")
    source = pacing.source(project_id)
    # Never measured (only Generate measures it first): the project stays without motion.
    moving = camera_motion.read(project_id).settings.method is not None
    runs[project_id] = Operation(
        operation_id=str(uuid.uuid4()),
        status="running",
        stage=STAGES[0],
        started_at=projects.now(),
    )
    return runs[project_id], source | {"project_id": project_id, "camera_motion": moving}


def pipeline(source, directory, stop, deadline):
    """The new blueprint and, for a project that has camera motion, its new measurement."""
    began = time.monotonic()
    _, blueprint = pacing.pipeline(
        source, directory, stop, min(deadline, began + pacing.TOTAL_SECONDS)
    )
    if blueprint.cut_detector == "unavailable":
        # Without it there are no flashes or blurs, and cuts it found earlier would be lost.
        raise engine.RetrievalFailure(
            "cut_detector_unavailable",
            "Finding flashes and blurs needs the optional visual extra, which did not run.",
        )
    if not source["camera_motion"]:
        return source, (blueprint, None)
    project_id = source["project_id"]
    runs[project_id] = runs[project_id].model_copy(update={"stage": STAGES[1]})
    engine._control.stop = stop
    paced = time.monotonic()
    try:
        motion = camera_motion.measure(
            source["path"],
            camera_motion.shot_ranges(blueprint),
            directory / "camera-motion",
            stop,
            deadline,
        )
    except (TimeoutError, engine.ProbeTimeout):
        raise engine.RetrievalFailure(
            "timeout", "Measuring camera motion exceeded its time bound."
        ) from None
    except engine.ProbeInterrupted:
        raise engine.RetrievalFailure("interrupted", "Re-analysis was interrupted.") from None
    except (engine.SizeLimit, engine.ToolOutputError, ValueError):
        raise engine.RetrievalFailure(
            "camera_motion_failed", "Camera motion could not be measured."
        ) from None
    finally:
        engine._control.stop = None
    logger.info(
        "Re-analysis: pacing %.2f s, camera motion %.2f s",
        paced - began,
        time.monotonic() - paced,
    )
    return source, (blueprint, motion)


def fail_operation(project_id, operation_id, failure):
    current = runs.get(project_id)
    if current and current.operation_id == operation_id:
        runs[project_id] = current.model_copy(
            update={
                "status": "failed",
                "stage": None,
                "finished_at": projects.now(),
                "failure_code": failure.code,
                "message": failure.message,
            }
        )
    if not failure.cleanup_safe:
        # Quarantine like every other job; the saved analysis itself stays ready.
        with projects.database() as db:
            db.execute(
                "UPDATE pacing_operations SET cleanup_safe=0 WHERE project_id=?", (project_id,)
            )


def measured(blueprint):
    """A blueprint without what differs between two runs over the same video."""
    return blueprint.model_dump(
        exclude={"analyzed_at", "timings", "tool_versions", "interpretation_limits"}
    )


def binding(operation_id, blueprint):
    return recipe.ReferenceBinding(
        operation_id=operation_id,
        source=blueprint.source,
        schema_version=blueprint.schema_version,
        algorithm_version=blueprint.algorithm_version,
        analyzed_at=blueprint.analyzed_at,
    )


def commit(project_id, operation_id, source, result, stop, deadline):
    blueprint, motion = result
    color.guard(stop, deadline)
    latest = pacing.source(project_id, stop, deadline)
    if (
        latest["reference_operation_id"] != source["reference_operation_id"]
        or latest["identity"] != blueprint.source
    ):
        raise engine.RetrievalFailure("source_changed", "The reference changed meanwhile.")
    clean_stage(operation_id)
    # Read before the transaction: these open their own connections.
    clips = {
        clip.id: edit_plan.frames(clip.metadata.duration_seconds, edit_plan.ROUND_FLOOR)
        for clip in clip_library.read(project_id).clips
        if clip.available
    }
    music = sequences.music(project_id)
    color.guard(stop, deadline)
    summary = Summary(changed=False, flashes=len(blueprint.flashes), blurs=len(blueprint.blurs))
    with projects.database() as db:
        project = projects.row_project(db, project_id)
        row = db.execute(
            "SELECT * FROM pacing_operations WHERE project_id=?", (project_id,)
        ).fetchone()
        if project["status"] != "active" or not row or row["state"] != "ready":
            raise engine.RetrievalFailure("interrupted", "The saved analysis changed meanwhile.")
        old = pacing.Blueprint.model_validate_json(row["blueprint"])
        if measured(old) != measured(blueprint):
            summary.changed = True
            before = binding(row["operation_id"], old)
            after = binding(operation_id, blueprint)
            db.execute(
                "UPDATE pacing_operations SET operation_id=?,started_at=?,finished_at=?,"
                "source_hash=?,algorithm_version=?,blueprint=? WHERE project_id=?",
                (
                    operation_id,
                    runs[project_id].started_at,
                    projects.now(),
                    blueprint.source.media_sha256,
                    pacing.ALGORITHM,
                    blueprint.model_dump_json(),
                    project_id,
                ),
            )
            update_sequence(db, project_id, before, after, blueprint, clips, music, summary)
            update_plan(db, project_id, before, after, old.shots == blueprint.shots, summary)
            db.execute("UPDATE projects SET updated_at=? WHERE id=?", (projects.now(), project_id))
        if motion and update_motion(db, project_id, source, motion):
            summary.changed = True
            moving = sum(bool(shot.moves) for shot in motion.shots)
            summary.notes.append(
                f"Camera motion was measured again: {moving} of {len(motion.shots)} "
                "reference shots move."
            )
    runs[project_id] = runs[project_id].model_copy(
        update={"status": "ready", "stage": None, "finished_at": projects.now(), "summary": summary}
    )


def update_motion(db, project_id, source, motion):
    """Save the new curves unless they are the saved ones; the on/off choice stays."""
    saved = camera_motion.saved(db, project_id)
    fields = camera_motion.measured(
        motion, source["reference_operation_id"], source["identity"].media_sha256
    )
    if all(getattr(saved, name) == value for name, value in fields.items() if name != "timings"):
        return False
    camera_motion.write(db, project_id, saved, **fields)
    return True


def updated(model, **changes):
    """A validated copy, unlike model_copy."""
    return type(model).model_validate(model.model_dump() | changes)


def span(slot):
    return slot.reference_start_frame, slot.reference_end_frame


def overlap(a, b):
    return min(a.reference_end_frame, b.reference_end_frame) - max(
        a.reference_start_frame, b.reference_start_frame
    )


def visible(slot):
    """The slot with the reference range that is not black."""
    start, end = slot.visible_reference
    return slot.model_copy(update={"reference_start_frame": start, "reference_end_frame": end})


def merge(old, fresh, clips):
    """The user's slots over a new analysis: (slots, {new slot id: old slot it follows or None}).

    A slot whose reference range is still a slot stays as it is, in place, with the new flash,
    blurs and black. A new range replaces the old slots it overlaps, at the first one's place, and
    follows the old slot that covers more than half of it: same clip, and the same source frame at
    the same reference frame. Black does not count, since its footage is not seen. Slots the user
    added have no range and stay; a new range that overlaps none of the user's slots is one they
    removed, and stays removed.
    """
    ranges = {span(slot): slot for slot in fresh}
    kept = {span(slot) for slot in old if span(slot) in ranges}
    loose = [s for s in old if s.reference_start_frame is not None and span(s) not in ranges]
    result, changed, replaced, places = [], {}, set(), {}
    for new in (s for s in fresh if span(s) not in kept):
        under = [s for s in loose if overlap(s, new) > 0]
        if not under:
            continue
        replaced |= {s.id for s in under}
        seen = visible(new)
        best = max(under, key=lambda s: overlap(s, seen))
        if overlap(best, seen) * 2 <= span(seen)[1] - span(seen)[0]:
            best = None
        changed[new.id] = best
        length = new.duration_frames
        # A clip that is missing now keeps its range, and the slot says so as it did before.
        available = clips.get(best.clip_id, 7200) if best and best.clip_id else 0
        if available >= length:
            start = best.source_start_frame + (new.reference_start_frame - span(best)[0])
            start = max(0, min(start, available - length, 3600))
            new = new.model_copy(
                update={
                    "clip_id": best.clip_id,
                    "source_hash": best.source_hash,
                    "source_start_frame": start,
                    "source_end_frame": start + length,
                }
            )
        places.setdefault(under[0].id, []).append(new)
    for slot in old:
        result += places.get(slot.id, [])
        if slot.id in replaced:
            continue
        new, length = ranges.get(span(slot)), slot.duration_frames
        if new:
            slot = slot.model_copy(
                update={
                    "flash": sequences.fitted(new.flash, length),
                    **sequences.fitted_blurs(new.blur_in, new.blur_out, length),
                    **sequences.fitted_blacks(new.black_in, new.black_out, length),
                }
            )
        result.append(slot)
    cursor, placed = 0, []
    for slot in result:
        end = cursor + slot.duration_frames
        placed.append(
            slot.model_copy(update={"output_start_frame": cursor, "output_end_frame": end})
        )
        cursor = end
    return placed, changed


def numbers(values):
    return ("slot " if len(values) == 1 else "slots ") + ", ".join(map(str, values))


def update_sequence(db, project_id, before, after, blueprint, clips, music, summary):
    row = db.execute("SELECT * FROM sequences WHERE project_id=?", (project_id,)).fetchone()
    if not row:
        return
    old = sequences.Sequence.model_validate_json(row["sequence"])
    if old.pacing != before:
        summary.notes.append(
            "Your slots were already out of date before this, so they were left alone. "
            "Regenerate them to use the new analysis."
        )
        return
    # The slots follow the audio they were made for, as they do until they are regenerated.
    mode, offset = (old.music.mode, old.music.offset_seconds) if old.music else music
    fresh, synced, _ = sequences.reference_slots(blueprint, mode, offset)
    slots, changed = merge(old.slots, fresh, clips)
    same = slots == old.slots
    edits = {
        "algorithm_version": sequences.ALGORITHM,
        "music": synced,
        "slots": slots,
        "output_frames": sum(slot.duration_frames for slot in slots),
        "revision": old.revision + 1,
        "updated_at": projects.now(),
    }
    try:
        new = updated(old, pacing=after, **({} if same else edits))
    except ValueError:
        raise engine.RetrievalFailure(
            "sequence_too_long",
            "The new cuts do not fit next to your own slots within 60 slots and 120 seconds.",
        ) from None
    db.execute(
        "UPDATE sequences SET revision=?,sequence=? WHERE project_id=?",
        (new.revision, new.model_dump_json(), project_id),
    )
    summary.changed_slots = len(changed)
    summary.kept_slots = len(slots) - len(changed)
    if same:
        return
    number = {slot.id: n for n, slot in enumerate(new.slots, 1)}
    unassigned = {slot.id for slot in new.slots if not slot.clip_id}
    summary.needs_footage = [number[id] for id in changed if id in unassigned]
    if summary.needs_footage:
        summary.notes.append(f"Choose footage for {numbers(summary.needs_footage)}.")
    dark = {s.id: (s.black_in, s.black_out) for s in old.slots}
    black = [
        number[s.id]
        for s in new.slots
        if (s.black_in or s.black_out) and dark.get(s.id) != (s.black_in, s.black_out)
    ]
    if black:
        summary.notes.append(f"The reference's black is now part of {numbers(black)}.")
    merged = len(old.slots) - len(new.slots)
    if merged > 0:
        summary.notes.append(
            f"{merged} {'slot is' if merged == 1 else 'slots are'} now part of a neighboring slot."
        )
    resized = [
        number[id]
        for id, source in changed.items()
        if source and source.duration_frames != span(source)[1] - span(source)[0]
    ]
    if resized:
        summary.notes.append(f"Your own length was reset in {numbers(resized)}.")
    lost = own_colors(db, project_id) - {str(slot.id) for slot in new.slots}
    recolored = [number[id] for id, source in changed.items() if source and str(source.id) in lost]
    if recolored:
        summary.notes.append(
            f"The slot's own color match was reset in {numbers(recolored)}; "
            "the clip's match is used instead."
        )
    sequences.prune_slot_colors(db, project_id, number)
    carry_framing(db, project_id, new, changed)
    rebind_captions(db, project_id, old, new, changed, summary)


def own_colors(db, project_id):
    """Ids of slots with their own colour match."""
    rows = db.execute(
        "SELECT key FROM color_matches WHERE project_id=? AND key LIKE 'slot:%'", (project_id,)
    )
    return {key.removeprefix("slot:") for (key,) in rows}


def carry_framing(db, project_id, new, changed):
    """Changed slots keep the framing choice and border check of the slot they follow."""
    row = db.execute(
        "SELECT settings FROM framing_settings WHERE project_id=?", (project_id,)
    ).fetchone()
    if not row:
        return
    settings = framing.Settings.model_validate_json(row[0])
    choices, decisions = dict(settings.slots), dict(settings.decisions)
    for slot in new.slots:
        source = changed.get(slot.id)
        if not source or slot.clip_id is None:
            continue
        if source.id in settings.slots:
            choices[slot.id] = settings.slots[source.id]
        decision = settings.decisions.get(str(source.id))
        if decision and (decision.clip_id, decision.start_frame, decision.end_frame) == (
            source.clip_id,
            source.source_start_frame,
            source.source_end_frame,
        ):
            decisions[str(slot.id)] = updated(
                decision,
                start_frame=slot.source_start_frame,
                end_frame=slot.source_end_frame,
                note=f"{decision.note[:440]} Carried over from the slot before re-analysis.",
            )
    ids = {slot.id for slot in new.slots}
    choices = {id: value for id, value in choices.items() if id in ids}
    decisions = {k: v for k, v in decisions.items() if k == "whole" or uuid.UUID(k) in ids}
    if choices == settings.slots and decisions == settings.decisions:
        return
    settings = updated(
        settings,
        slots=choices,
        decisions=decisions,
        revision=settings.revision + 1,
        updated_at=projects.now(),
    )
    db.execute(
        "UPDATE framing_settings SET revision=?,settings=? WHERE project_id=?",
        (settings.revision, settings.model_dump_json(), project_id),
    )


def played(sequence):
    """(clip, source frame) at each output frame."""
    return [
        (slot.clip_id, slot.source_start_frame + frame)
        for slot in sequence.slots
        for frame in range(slot.duration_frames)
    ]


def rebind_captions(db, project_id, old, new, changed, summary):
    """Captions follow the slots' new revision when no timing moved; text and style never change."""
    row = db.execute("SELECT * FROM caption_tracks WHERE project_id=?", (project_id,)).fetchone()
    if not row or row["state"] != "ready":
        return
    import captions  # Imports modules that import sequences.

    track = captions.Track.model_validate_json(row["track"])
    if track.timeline is None or track.timeline.sequence_revision != old.revision:
        return
    starts = {slot.id: slot.output_start_frame for slot in new.slots if slot.id not in changed}
    fits = (
        new.output_frames == old.output_frames
        and all(slot.clip_id for slot in new.slots)
        and all(starts.get(s.id, s.output_start_frame) == s.output_start_frame for s in old.slots)
        # Automatic captions transcribe the output: its own footage must still sound the same.
        and (
            track.automatic_binding is None
            or track.automatic_binding.audio.mode == "reference"
            or played(old) == played(new)
        )
    )
    if not fits:
        summary.notes.append("Check your captions against the new slots, then save them again.")
        return
    timeline = updated(
        track.timeline,
        sequence_revision=new.revision,
        sequence_sources={str(s.clip_id): s.source_hash for s in new.slots},
    )
    automatic = track.automatic_binding
    track = updated(
        track,
        timeline=timeline,
        automatic_binding=automatic and updated(automatic, timeline=timeline),
        revision=track.revision + 1,
        updated_at=projects.now(),
    )
    db.execute(
        "UPDATE caption_tracks SET revision=?,track=? WHERE project_id=?",
        (track.revision, track.model_dump_json(), project_id),
    )


def update_plan(db, project_id, before, after, same_shots, summary):
    """A single-clip cut plan only uses the shots' lengths: it stays valid while they are equal."""
    row = db.execute("SELECT * FROM edit_plans WHERE project_id=?", (project_id,)).fetchone()
    if not row or row["state"] != "ready":
        return
    plan = edit_plan.Plan.model_validate_json(row["plan"])
    if plan.pacing != before:
        return
    if not same_shots:
        summary.notes.append(
            "The shot lengths changed, so regenerate the single-clip cut plan before using it."
        )
        return
    db.execute(
        "UPDATE edit_plans SET plan=? WHERE project_id=?",
        (updated(plan, pacing=after).model_dump_json(), project_id),
    )
