import math
import threading
import time
import uuid

import pytest
from pydantic import ValidationError

import clip_library
import color_analysis as color
import color_recipe
import color_transfer as transfer
import grading
import projects
import sequence
from references import ReferenceError
from tests.test_color_analysis import local as color_fixture
from tests.test_color_recipe import seed_analyses
from tests.test_reanalysis import project, save


@pytest.fixture
def local(monkeypatch, tmp_path):
    yield from color_fixture.__wrapped__(monkeypatch, tmp_path)


def textured(offset=0):
    return [
        tuple(transfer.clamp(v + offset) for v in (r / 10, g / 10, b / 10))
        for r in range(1, 10, 2)
        for g in range(1, 10, 2)
        for b in range(1, 10, 2)
    ]


def test_stable_tone_chroma_flat_clipped_and_strength(tmp_path):
    source = textured()
    model = transfer.fit(source, source)
    for rgb in source:
        assert transfer.apply(rgb, model, transfer.Controls(strength=1)) == pytest.approx(
            rgb, abs=1e-8
        )
    target = [(0.08 + r * 0.9, g * 0.85, b * 0.8) for r, g, b in source]
    model = transfer.fit(source, target)
    original = (0.2, 0.4, 0.6)
    assert transfer.apply(original, model, transfer.Controls(strength=0)) == original
    half = transfer.apply(original, model, transfer.Controls(strength=0.5))
    full = transfer.apply(original, model, transfer.Controls(strength=1))
    assert half == pytest.approx(tuple((a + b) / 2 for a, b in zip(original, full)))
    assert full != pytest.approx(original, abs=0.01)
    for samples in (
        [(0.0, 0.0, 0.0)] * 100,
        [(0.999, 0.999, 0.999)] * 100,
        [(0.5, 0.5, 0.5)] * 100,
    ):
        model = transfer.fit(samples, target)
        for rgb in ((0, 0, 0), (0.5, 0.5, 0.5), (1, 1, 1)):
            actual = transfer.apply(rgb, model, transfer.Controls(strength=1))
            assert all(math.isfinite(v) and 0 <= v <= 1 for v in actual)
        transfer.cube(tmp_path / "generated.cube", model, transfer.Controls())
        assert (tmp_path / "generated.cube").stat().st_size < 160000
    with pytest.raises(ValidationError):
        transfer.Controls(strength=float("nan"))
    with pytest.raises(ValueError):
        transfer.fit([(float("nan"), 0, 0)], target)


def test_persistent_modes_revision_immutable_analyses_and_source_staleness(local):
    client, directory, _ = local
    saved, url = seed_analyses(client, directory)
    id = saved["id"]
    original = color_recipe.bindings(id)
    assert grading.read_settings(id).mode == "basic"  # Old recipe behavior until explicit choice.
    assert client.post(url + "/generate", json={"expected_revision": 0}).status_code == 200
    prior_recipe = color_recipe.read(id).recipe
    clip = clip_library.read(id).clips[0]
    match = grading.Match(
        key=f"clip:{clip.id}",
        clip_id=clip.id,
        source_hash=clip.sha256,
        reference=grading.reference_binding(id),
        model=transfer.fit(textured(), textured(0.1)),
        ffmpeg_version="fixture",
        prepared_at=projects.now(),
    )
    with projects.database() as db:
        db.execute(
            "INSERT INTO color_matches VALUES(?,?,?)", (id, match.key, match.model_dump_json())
        )
    endpoint = f"/api/projects/{id}/grading"
    body = {"expected_revision": 0, "mode": "transfer", "controls": {match.key: {"strength": 0.7}}}
    for field, value in (
        ("strength", -0.1),
        ("strength", 1.01),
        ("shadows", 0.11),
        ("saturation", 1.21),
        ("highlight_red", -0.09),
    ):
        bad = body | {"controls": {match.key: {field: value}}}
        assert client.post(endpoint, json=bad).status_code == 422
    assert (
        client.post(
            endpoint,
            content='{"expected_revision":0,"mode":"transfer",'
            '"controls":{"' + match.key + '":{"strength":NaN}}}',
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    assert client.post(endpoint, json=body).status_code == 200
    assert client.post(endpoint, json=body).status_code == 409
    result = client.get(endpoint).json()
    assert result["settings"]["mode"] == "transfer" and result["entries"][0]["valid"]
    assert result["settings"]["controls"][match.key]["strength"] == 0.7
    assert color_recipe.bindings(id) == original and color_recipe.read(id).recipe == prior_recipe
    bound = grading.snapshot(id, [clip.id])
    assert grading.routed(bound, clip.id)[0] == match
    path, _ = clip_library.source(id, clip.id)
    path.write_bytes(b"changed")
    assert client.get(endpoint).json()["entries"][0]["valid"] is False
    with pytest.raises(ReferenceError):
        grading.snapshot(id, [clip.id])
    assert (
        client.post(endpoint, json={"expected_revision": 1, "mode": "transfer"}).status_code == 409
    )
    assert (
        client.post(
            endpoint,
            json={"expected_revision": 1, "mode": "original", "shot_slots": [str(uuid.uuid4())]},
        ).status_code
        == 200
    )
    assert grading.read_settings(id).mode == "original"


def test_worker_publication_rejects_changed_revision_and_preserves_prior(local, monkeypatch):
    client, directory, _ = local
    saved, _ = seed_analyses(client, directory)
    id = saved["id"]
    operation, data = grading.begin_operation(id, grading.Prepare(expected_revision=0))
    stage = grading.staging(operation.operation_id)
    stage.mkdir(parents=True)
    target = data["targets"][0]
    match = grading.Match(
        key=target["key"],
        clip_id=target["clip"].id,
        source_hash=target["clip"].sha256,
        reference=data["binding"],
        model=transfer.fit(textured(), textured(0.1)),
        ffmpeg_version="fixture",
        prepared_at=projects.now(),
    )
    prepared = grading.Prepared(matches=[match])
    grading.save(id, grading.Save(expected_revision=0, mode="original"))
    with pytest.raises(ReferenceError) as exc:
        grading.commit(
            id, operation.operation_id, data, prepared, threading.Event(), time.monotonic() + 10
        )
    assert exc.value.code == "revision_conflict"
    assert not grading.get_operation(id).entries
    grading.clean_stage(operation.operation_id)


def test_a_moved_slot_blocks_neither_other_edits_nor_its_own_rematch(local, monkeypatch):
    client, id, slots = project(local)
    clip = clip_library.read(id).clips[0]
    binding = color_recipe.ReferenceBinding(
        source=color.source(id)["identity"],
        operation_id=uuid.uuid4(),
        schema_version=1,
        algorithm_version="fixture",
        analyzed_at=projects.now(),
    )
    monkeypatch.setattr(grading, "reference_binding", lambda *_, **__: binding)
    monkeypatch.setattr(color, "source", lambda *_: {"path": "unused"})

    def matched(slot=None):
        return grading.Match(
            key=f"slot:{slot['id']}" if slot else f"clip:{clip.id}",
            clip_id=clip.id,
            source_hash=clip.sha256,
            reference=binding,
            slot_id=slot and slot["id"],
            sequence_revision=slot and 2,
            source_interval=slot
            and (slot["source_start_frame"] / 30, slot["source_end_frame"] / 30),
            reference_interval=slot
            and (slot["reference_start_frame"] / 30, slot["reference_end_frame"] / 30),
            model=transfer.fit(textured(), textured(0.1)),
            ffmpeg_version="fixture",
            prepared_at=projects.now(),
        )

    with projects.database() as db:
        for match in [matched(), matched(slots[0]), matched(slots[1])]:
            db.execute(
                "INSERT INTO color_matches VALUES(?,?,?)", (id, match.key, match.model_dump_json())
            )
    first, second, third = (slot["id"] for slot in slots)
    url = f"/api/projects/{id}/grading"
    body = {
        "expected_revision": 0,
        "mode": "transfer",
        "controls": {f"slot:{first}": {"strength": 0.7}, f"slot:{second}": {"strength": 0.7}},
        "shot_slots": [first, second],
    }
    assert client.post(url, json=body).status_code == 200

    moved = [slots[0] | {"source_start_frame": slots[0]["source_start_frame"] + 1}, *slots[1:]]
    save(client, id, moved)
    body["expected_revision"] = 1
    body["controls"][f"slot:{second}"] = {"strength": 0.4}
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    settings = response.json()["settings"]
    assert settings["controls"][f"slot:{first}"]["strength"] == 0.7
    assert settings["controls"][f"slot:{second}"]["strength"] == 0.4
    assert settings["shot_slots"] == [first, second]

    # The old match is never used, and only the moved slot is matched again.
    saved = sequence.read(id).sequence
    with pytest.raises(ReferenceError, match="Slot 1") as stale:
        grading.snapshot(id, [clip.id], saved.slots)
    assert stale.value.status_code == 409
    request = grading.Prepare(
        expected_revision=2, shot_slots=[first], expected_sequence_revision=saved.revision
    )
    _, data = grading.begin_operation(id, request)
    assert [target["key"] for target in data["targets"]] == [f"slot:{first}"]
    # A slot without a valid match still cannot be newly selected.
    body |= {"expected_revision": 2, "shot_slots": [first, second, third]}
    assert client.post(url, json=body).status_code == 409
