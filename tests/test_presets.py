import json
from pathlib import Path

import pytest
from screen_assist.presets import PresetError, PresetStore


def store(tmp_path: Path) -> PresetStore:
    return PresetStore(tmp_path / "presets.json", tmp_path / "contexts")


def test_creates_defaults(tmp_path):
    s = store(tmp_path)
    assert (tmp_path / "presets.json").exists()
    ids = [p["id"] for p in s.data["presets"]]
    assert ids == ["general", "job-applications"]
    assert s.data["active"] == "general"
    general = s.get_active()
    assert general["builtin"] is True
    assert [a["label"] for a in general["actions"]] == [
        "Explain this", "Summarize", "Suggest response", "Next action"]
    job = s.data["presets"][1]
    assert len(job["actions"]) == 4 and job["contexts"] == []


def test_corrupt_file_regenerates(tmp_path):
    path = tmp_path / "presets.json"
    path.write_text("{not json")
    s = PresetStore(path, tmp_path / "contexts")
    assert s.data["active"] == "general"
    assert (tmp_path / "presets.json.bad").exists()


def test_set_active_persists_and_validates(tmp_path):
    s = store(tmp_path)
    s.set_active("job-applications")
    assert PresetStore(s.path, s.contexts_dir).data["active"] == "job-applications"
    with pytest.raises(PresetError, match="unknown preset"):
        s.set_active("nope")


def test_active_falls_back_to_general(tmp_path):
    s = store(tmp_path)
    s.data["active"] = "ghost"
    assert s.get_active()["id"] == "general"
    assert s.data["active"] == "general"


def test_resolve_action(tmp_path):
    s = store(tmp_path)
    a = s.resolve_action("general", 1)
    assert a["label"] == "Summarize"
    with pytest.raises(PresetError):
        s.resolve_action("general", 99)
    with pytest.raises(PresetError):
        s.resolve_action("general", "one")
    with pytest.raises(PresetError):
        s.resolve_action("ghost", 0)


def test_upsert_creates_with_slug_id(tmp_path):
    s = store(tmp_path)
    p = s.upsert({"name": "House Hunting!", "actions": [
        {"label": "Assess listing", "instruction": "Assess this listing."}]})
    assert p["id"] == "house-hunting"
    assert p["builtin"] is False and p["contexts"] == []
    assert s.resolve_action("house-hunting", 0)["label"] == "Assess listing"


def test_upsert_updates_preserving_contexts_and_builtin(tmp_path):
    s = store(tmp_path)
    s.data["presets"][0]["contexts"] = ["x.md"]
    p = s.upsert({"id": "general", "name": "General", "actions": [
        {"label": "Only", "instruction": "One."}],
        "contexts": ["injected.md"], "builtin": False})
    assert p["contexts"] == ["x.md"]        # incoming contexts ignored
    assert p["builtin"] is True             # incoming builtin ignored
    assert len(p["actions"]) == 1


def test_validation_rules(tmp_path):
    s = store(tmp_path)
    ok = {"label": "L", "instruction": "I"}
    with pytest.raises(PresetError, match="name"):
        s.upsert({"name": "", "actions": [ok]})
    with pytest.raises(PresetError, match="1-6 actions"):
        s.upsert({"name": "A", "actions": []})
    with pytest.raises(PresetError, match="1-6 actions"):
        s.upsert({"name": "A", "actions": [ok] * 7})
    with pytest.raises(PresetError, match="1-24"):
        s.upsert({"name": "A", "actions": [{"label": "x" * 25, "instruction": "i"}]})
    with pytest.raises(PresetError, match="1-2000"):
        s.upsert({"name": "A", "actions": [{"label": "l", "instruction": "x" * 2001}]})
    with pytest.raises(PresetError, match="already exists"):
        s.upsert({"name": "GENERAL", "actions": [ok]})
    with pytest.raises(PresetError, match="renamed"):
        s.upsert({"id": "general", "name": "Different", "actions": [ok]})


def test_delete_rules_and_active_fallback(tmp_path):
    s = store(tmp_path)
    with pytest.raises(PresetError, match="deleted"):
        s.delete("general")
    s.set_active("job-applications")
    (s.contexts_dir / "job-applications").mkdir(parents=True)
    (s.contexts_dir / "job-applications" / "resume.md").write_text("hi")
    s.delete("job-applications")
    assert s.data["active"] == "general"
    assert not (s.contexts_dir / "job-applications").exists()
    with pytest.raises(PresetError, match="unknown"):
        s.delete("job-applications")


def test_idless_upsert_slug_collision_rejected(tmp_path):
    s = store(tmp_path)
    with pytest.raises(PresetError, match="already exists"):
        s.upsert({"name": "General!!!", "actions": [
            {"label": "Only", "instruction": "One."}]})
    # builtin untouched
    assert len(s._find("general")["actions"]) == 4


def test_idless_upsert_slug_collision_nonbuiltin_rejected(tmp_path):
    s = store(tmp_path)
    with pytest.raises(PresetError, match="already exists"):
        s.upsert({"name": "Job Applications ", "actions": [
            {"label": "L", "instruction": "I"}]})


def test_public_message_shape(tmp_path):
    s = store(tmp_path)
    m = s.public_message()
    assert m["type"] == "presets" and m["active"] == "general"
    assert isinstance(m["presets"], list) and m["presets"][0]["id"] == "general"
