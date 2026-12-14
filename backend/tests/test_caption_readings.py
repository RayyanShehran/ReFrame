import pytest

import caption_readings as readings
import projects
from tests.test_projects import create  # noqa: F401
from tests.test_projects import local as local


def test_readings_bind_source_and_tool_without_altering_project(local):
    client, _, _ = local
    project = create(client)
    pid = project["id"]
    namespace = readings.identity({"hash": "a"}, {"model": "v1"})
    readings.save(pid, "handwriting", namespace, "crop", b"observed words")
    assert readings.read(pid, "handwriting", namespace, "crop") == b"observed words"
    assert (
        readings.read(pid, "handwriting", readings.identity({"hash": "b"}, {"model": "v1"}), "crop")
        is None
    )
    assert (
        readings.read(pid, "handwriting", readings.identity({"hash": "a"}, {"model": "v2"}), "crop")
        is None
    )
    assert readings.read(pid, "ocr", namespace, "crop") is None
    assert client.get(f"/api/projects/{pid}").json() == project


def test_cache_is_bounded_and_cascades_without_resurrecting_deleted_projects(local):
    client, _, _ = local
    pid = create(client)["id"]
    for i in range(602):
        readings.save(pid, "ocr", "namespace", str(i), b"safe TSV")
    assert readings.read(pid, "ocr", "namespace", "0") is None
    assert readings.read(pid, "ocr", "namespace", "601") == b"safe TSV"
    with projects.database() as db:
        assert db.execute("SELECT count(*) FROM caption_readings").fetchone()[0] == 600
        db.execute("DELETE FROM projects WHERE id=?", (pid,))
    readings.save(pid, "ocr", "namespace", "late", b"late worker")
    assert readings.read(pid, "ocr", "namespace", "late") is None
    with pytest.raises(ValueError, match="payload"):
        readings.save(pid, "ocr", "namespace", "oversized", b"x" * (readings.MAX_PAYLOAD + 1))


def test_late_generation_cannot_overwrite_a_newer_correction(local):
    import json
    import uuid

    import generation

    client, _, _ = local
    pid = create(client)["id"]
    stale = generation.Operation(
        project_id=pid, operation_id=str(uuid.uuid4()), revision=1, status="failed"
    )
    newer = stale.model_copy(update={"revision": 2, "message": "Saved correction"})
    with projects.database() as db:
        db.execute(
            "INSERT INTO generation_operations VALUES(?,?,?,?,?,?,?)",
            (pid, stale.operation_id, 2, "failed", newer.model_dump_json(), "{}", 1),
        )
    generation.persist(pid, stale, {})
    with projects.database() as db:
        saved = json.loads(
            db.execute(
                "SELECT operation FROM generation_operations WHERE project_id=?", (pid,)
            ).fetchone()[0]
        )
    assert saved["revision"] == 2 and saved["message"] == "Saved correction"


def test_retry_reuses_completed_model_facts_and_only_submits_missing_crops(local, monkeypatch):
    import json
    import time

    import automatic_captions as automatic

    client, directory, _ = local
    pid = create(client)["id"]
    names = ["a" * 64 + ".png", "b" * 64 + ".png", "c" * 64 + ".png"]
    calls = []

    def model(args, stage, pending, deadline, *, persist):
        calls.append(pending)
        chosen = pending[:2]
        payload = {
            "engine": "test",
            "results": [
                {"name": n, "text": "Observed words", "score": 0.9, "capped": False} for n in chosen
            ],
        }
        persist(payload)
        return payload, len(chosen) != len(pending)

    monkeypatch.setattr(automatic, "run_handwriting", model)
    first = automatic.cached_handwriting(
        pid, "source-model", directory, names, time.monotonic() + 60
    )
    second = automatic.cached_handwriting(
        pid, "source-model", directory, names, time.monotonic() + 60
    )
    assert first[1:] == (True, 3, 0)
    assert second[1:] == (False, 1, 2) and calls == [names, names[2:]]
    assert {r["name"] for r in second[0]["results"]} == set(names)
    assert json.loads((directory / "request.json").read_text()) == names[2:]


def test_raw_cache_keeps_the_existing_aggregate_byte_budget(local):
    client, _, _ = local
    pid = create(client)["id"]
    for i in range(33):
        readings.save(pid, "ocr", "namespace", f"{i:03}", b"x" * readings.MAX_PAYLOAD)
    with projects.database() as db:
        assert (
            db.execute(
                "SELECT sum(length(payload)) FROM caption_readings WHERE kind='ocr'"
            ).fetchone()[0]
            == 4 * 1024 * 1024
        )
    assert readings.read(pid, "ocr", "namespace", "000") is None


def test_completed_model_readings_are_consumed_after_inference_deadline(
    local, monkeypatch, tmp_path
):
    import json
    import time

    import automatic_captions as automatic

    client, _, _ = local
    pid = create(client)["id"]
    saved = "a" * 64 + ".png"
    pending = "b" * 64 + ".png"
    payload = {
        "engine": "cached-test",
        "results": [
            {"name": saved, "text": "Actual completed reading", "score": 0.97, "capped": False}
        ],
    }
    readings.save(pid, "handwriting", "namespace", saved, json.dumps(payload).encode())
    monkeypatch.setattr(
        automatic,
        "run_handwriting",
        lambda *a, **k: pytest.fail("Expired budget cannot launch inference"),
    )
    result, limited, attempted, restored = automatic.cached_handwriting(
        pid, "namespace", tmp_path, [saved, pending], time.monotonic() - 1
    )
    assert result == payload and limited and attempted == 0 and restored == 1


def test_local_vision_readings_have_their_own_bounded_kind(local):
    client, _, _ = local
    pid = create(client)["id"]
    namespace = readings.identity({"hash": "a"}, {"model": "qwen2.5vl:3b"})
    readings.save(pid, "handwriting", namespace, "crop", b"model words")
    readings.save(pid, "vision", namespace, "crop", b'{"text": "vision words"}')
    assert readings.read(pid, "vision", namespace, "crop") == b'{"text": "vision words"}'
    assert readings.read(pid, "handwriting", namespace, "crop") == b"model words"
    for i in range(readings.LIMITS["vision"] + 2):
        readings.save(pid, "vision", namespace, str(i), b"NONE")
    with projects.database() as db:
        counts = dict(db.execute("SELECT kind, count(*) FROM caption_readings GROUP BY kind"))
    assert counts == {"handwriting": 1, "vision": readings.LIMITS["vision"]}


def test_schema_23_readings_survive_the_vision_kind_migration(local):
    client, _, _ = local
    pid = create(client)["id"]
    readings.save(pid, "ocr", "namespace", "kept", b"saved TSV")
    readings.save(pid, "handwriting", "namespace", "kept", b"saved words")
    with projects.database() as db:  # put the table back exactly as schema 23 created it
        db.execute("ALTER TABLE caption_readings RENAME TO old_readings")
        db.execute("""CREATE TABLE caption_readings (
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('ocr','handwriting')), namespace TEXT NOT NULL,
            key TEXT NOT NULL, payload BLOB NOT NULL, saved_at TEXT NOT NULL,
            PRIMARY KEY(project_id,kind,namespace,key))""")
        db.execute("INSERT INTO caption_readings SELECT * FROM old_readings")
        db.execute("DROP TABLE old_readings")
        db.execute("PRAGMA user_version = 23")
    projects.initialize()
    with projects.database() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 24
    assert readings.read(pid, "ocr", "namespace", "kept") == b"saved TSV"
    assert readings.read(pid, "handwriting", "namespace", "kept") == b"saved words"
    readings.save(pid, "vision", "namespace", "new", b"NONE")
    assert readings.read(pid, "vision", "namespace", "new") == b"NONE"
