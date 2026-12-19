import datetime
from pathlib import Path

import pytest

from screen_assist.vault import VaultError, append_note, format_entry

NOW = datetime.datetime(2026, 7, 11, 14, 32)


def test_new_file_gets_day_header(tmp_path):
    d = tmp_path / "notes"
    d.mkdir()
    p = append_note(str(d), "My Page", "https://ex.com", "claude", "fable",
                    "the answer", now=NOW)
    text = p.read_text()
    assert p.name == "2026-07-11.md"
    assert text.startswith("# Screen Assist — 2026-07-11\n")
    assert "## My Page (14:32)" in text
    assert "**Source:** https://ex.com · claude/fable" in text
    assert "the answer" in text


def test_second_save_appends_without_second_header(tmp_path):
    d = tmp_path / "notes"
    d.mkdir()
    append_note(str(d), "A", "u1", "claude", None, "one", now=NOW)
    p = append_note(str(d), "B", "u2", "codex", "x", "two", now=NOW)
    text = p.read_text()
    assert text.count("# Screen Assist —") == 1
    assert text.index("## A") < text.index("## B")
    assert "one" in text and "two" in text


def test_model_none_or_default_renders_default(tmp_path):
    d = tmp_path / "n"
    d.mkdir()
    p = append_note(str(d), "T", "u", "claude", None, "c", now=NOW)
    assert "claude/default" in p.read_text()
    e = format_entry("T", "u", "codex", "default", "c", NOW)
    assert "codex/default" in e


def test_title_newlines_stripped_and_empty_title(tmp_path):
    e = format_entry("evil\ntitle\r\nhere", "u", "a", "m", "c", NOW)
    assert "## evil title here (14:32)" in e
    assert format_entry("", "u", "a", "m", "c", NOW).startswith("\n## (untitled)")


def test_missing_parent_raises_vault_error(tmp_path):
    with pytest.raises(VaultError, match="vault not reachable"):
        append_note(str(tmp_path / "gone" / "notes"), "T", "u", "a", "m", "c",
                    now=NOW)


def test_save_dir_itself_created_when_parent_exists(tmp_path):
    d = tmp_path / "notes"  # does not exist; parent tmp_path does
    p = append_note(str(d), "T", "u", "a", "m", "c", now=NOW)
    assert p.parent == d and p.exists()


def test_path_ignores_frame_fields(tmp_path):
    d = tmp_path / "notes"
    d.mkdir()
    p = append_note(str(d), "../../etc/passwd", "../../x", "a", "m",
                    "../content", now=NOW)
    assert p == d / "2026-07-11.md"          # path untouched by fields
    assert "../../etc/passwd" in p.read_text()  # they land in content only


from screen_assist.vault import append_entries

QA = {"question": "What repos?", "answer": "Two.", "context": "Waterfox · GH (https://g)",
      "agent": "claude", "model": None, "excerpt": "line a\nline b"}


def test_qa_entry_renders_question_context_excerpt_answer(tmp_path):
    d = tmp_path / "notes"
    d.mkdir()
    text = append_entries(str(d), [QA], now=NOW).read_text()
    assert text.startswith("# Screen Assist — 2026-07-11\n")
    assert "## 14:32 · What repos?" in text
    assert "**Context:** Waterfox · GH (https://g) · claude/default" in text
    assert "> line a\n> line b" in text
    assert "**Answer:**\nTwo." in text


def test_qa_heading_is_one_short_line(tmp_path):
    d = tmp_path / "notes"
    d.mkdir()
    text = append_entries(str(d), [dict(QA, question="a\nb " + "x" * 200)], now=NOW).read_text()
    heading = next(l for l in text.splitlines() if l.startswith("## 14:32 · "))
    q = heading.removeprefix("## 14:32 · ")
    assert len(q) <= 80 and q.endswith("…") and q.startswith("a b x")


def test_qa_redacts_question_and_excerpt(tmp_path):
    d = tmp_path / "notes"
    d.mkdir()
    key = "sk-ant-api03-" + "A" * 40
    text = append_entries(str(d), [dict(QA, question=f"is {key} ok", excerpt=key)],
                          now=NOW).read_text()
    assert key not in text


def test_append_entries_writes_all_in_order(tmp_path):
    d = tmp_path / "notes"
    d.mkdir()
    text = append_entries(str(d), [dict(QA, question="First"), dict(QA, question="Second")],
                          now=NOW).read_text()
    assert text.index("· First") < text.index("· Second")
    assert text.count("# Screen Assist — ") == 1


def test_append_entries_unreachable_raises(tmp_path):
    with pytest.raises(VaultError):
        append_entries(str(tmp_path / "gone" / "notes"), [QA], now=NOW)


def test_qa_escapes_html_in_question_and_excerpt(tmp_path):
    # Page text like `File "x.py", in <module>` must not open an HTML block in Obsidian.
    d = tmp_path / "notes"
    d.mkdir()
    text = append_entries(str(d), [dict(QA, question="why <module>?",
                                        excerpt='File "x.py", line 6, in <module>')],
                          now=NOW).read_text()
    assert "## 14:32 · why \\<module>?" in text
    assert '> File "x.py", line 6, in \\<module>' in text
    assert " <module>" not in text
