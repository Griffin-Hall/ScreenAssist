import os
from pathlib import Path

import pytest
from screen_assist.presets import (
    COMBINED_CONTEXT_CAP, PresetError, PresetStore)


def store(tmp_path: Path) -> PresetStore:
    return PresetStore(tmp_path / "presets.json", tmp_path / "contexts")


def test_add_context_stores_with_perms(tmp_path):
    s = store(tmp_path)
    name = s.add_context("general", "My Resume.md", b"# resume")
    assert name == "My_Resume.md"
    f = s.contexts_dir / "general" / name
    assert f.read_text() == "# resume"
    assert oct(f.stat().st_mode & 0o777) == "0o600"
    assert oct(f.parent.stat().st_mode & 0o777) == "0o700"
    assert s._find("general")["contexts"] == [name]


def test_add_context_overwrite_does_not_duplicate(tmp_path):
    s = store(tmp_path)
    s.add_context("general", "r.md", b"v1")
    s.add_context("general", "r.md", b"v2")
    assert s._find("general")["contexts"] == ["r.md"]
    assert (s.contexts_dir / "general" / "r.md").read_text() == "v2"


def test_add_context_rejections(tmp_path):
    s = store(tmp_path)
    with pytest.raises(PresetError, match="512 KB"):
        s.add_context("general", "big.md", b"x" * (512 * 1024 + 1))
    with pytest.raises(PresetError, match="only .md, .txt or .pdf"):
        s.add_context("general", "evil.sh", b"x")
    with pytest.raises(PresetError, match="unknown preset"):
        s.add_context("ghost", "r.md", b"x")
    for i in range(3):
        s.add_context("general", f"f{i}.md", b"x")
    with pytest.raises(PresetError, match="max 3"):
        s.add_context("general", "f4.md", b"x")


def test_remove_context(tmp_path):
    s = store(tmp_path)
    s.add_context("general", "r.md", b"x")
    s.remove_context("general", "r.md")
    assert s._find("general")["contexts"] == []
    assert not (s.contexts_dir / "general" / "r.md").exists()


def test_remove_context_rejects_untracked_and_traversal(tmp_path):
    s = store(tmp_path)
    victim = tmp_path / "victim.txt"
    victim.write_text("precious")
    with pytest.raises(PresetError, match="unknown context file"):
        s.remove_context("general", "../../victim.txt")
    assert victim.exists()
    with pytest.raises(PresetError, match="unknown context file"):
        s.remove_context("general", "not-tracked.md")


def test_read_contexts_with_cap_and_missing(tmp_path):
    s = store(tmp_path)
    s.add_context("general", "a.md", b"A" * (COMBINED_CONTEXT_CAP - 10))
    s.add_context("general", "b.md", b"B" * 100)
    s.add_context("general", "c.md", b"C" * 100)
    (s.contexts_dir / "general" / "c.md").unlink()  # disappears from disk
    pairs, missing = s.read_contexts("general")
    assert [n for n, _ in pairs] == ["a.md", "b.md"]
    assert missing == ["c.md"]
    combined = sum(len(t) for _, t in pairs)
    assert combined <= COMBINED_CONTEXT_CAP + len("\n[truncated]")
    assert pairs[1][1].endswith("[truncated]")


def test_pdf_missing_poppler_message(tmp_path, monkeypatch):
    import screen_assist.presets as presets_mod

    def fake_run(*a, **k):
        raise FileNotFoundError("pdftotext")
    monkeypatch.setattr(presets_mod.subprocess, "run", fake_run)
    s = store(tmp_path)
    with pytest.raises(PresetError, match=r"poppler \(sudo pacman -S poppler\)"):
        s.add_context("general", "cv.pdf", b"%PDF-1.4 fake")


def test_pdf_stored_as_txt(tmp_path, monkeypatch):
    import screen_assist.presets as presets_mod

    def fake_run(cmd, **k):
        Path(cmd[2]).write_text("extracted text")
        class R: returncode = 0
        return R()
    monkeypatch.setattr(presets_mod.subprocess, "run", fake_run)
    s = store(tmp_path)
    name = s.add_context("general", "cv.pdf", b"%PDF-1.4 fake")
    assert name == "cv.pdf.txt"
    assert (s.contexts_dir / "general" / name).read_text() == "extracted text"
