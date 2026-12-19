"""Append-only daily-note writer for the Obsidian vault.

The file path derives ONLY from the configured save dir plus today's date;
caller-supplied fields (title/url/content) appear in file CONTENT only.
Never overwrites, truncates, or deletes."""
import datetime
from pathlib import Path

from screen_assist.redact import redact


class VaultError(Exception):
    pass


def format_entry(title, url, agent, model, content,
                 now: datetime.datetime) -> str:
    title = " ".join(str(title or "").split()) or "(untitled)"
    model_label = model if model and model != "default" else "default"
    return (
        f"\n## {title} ({now:%H:%M})\n"
        f"**Source:** {url or '(no url)'} · {agent or '?'}/{model_label}\n\n"
        f"{str(content or '').strip()}\n"
    )


def _append(save_dir: str, text: str, now: datetime.datetime) -> Path:
    base = Path(save_dir)
    if not base.parent.exists():
        raise VaultError("vault not reachable")
    base.mkdir(exist_ok=True)  # only the save dir itself, never parents
    path = base / f"{now:%Y-%m-%d}.md"
    if not path.exists():
        text = f"# Screen Assist — {now:%Y-%m-%d}\n" + text
    with path.open("a", encoding="utf-8") as f:
        f.write(text)
    return path


def append_note(save_dir: str, title, url, agent, model, content,
                now: datetime.datetime | None = None) -> Path:
    now = now or datetime.datetime.now()
    return _append(save_dir, format_entry(title, url, agent, model, content, now), now)


QUESTION_CAP = 80
EXCERPT_CAP = 500


def _no_html(text: str) -> str:
    """Stop page text like `<module>` from opening an HTML block in Obsidian."""
    return text.replace("<", "\\<")


def format_qa_entry(entry: dict, now: datetime.datetime) -> str:
    question = " ".join(redact(str(entry.get("question") or "")).split()) or "(no question)"
    if len(question) > QUESTION_CAP:
        question = question[:QUESTION_CAP - 1] + "…"
    question = _no_html(question)
    model = entry.get("model")
    model_label = model if model and model != "default" else "default"
    lines = [f"\n## {now:%H:%M} · {question}",
             f"**Context:** {entry.get('context') or '?'} · {entry.get('agent') or '?'}/{model_label}"]
    excerpt = redact(str(entry.get("excerpt") or "")).strip()[:EXCERPT_CAP]
    lines += [f"> {_no_html(line)}" for line in excerpt.splitlines()]
    lines += ["", "**Answer:**", str(entry.get("answer") or "").strip(), ""]
    return "\n".join(lines)


def append_entries(save_dir: str, entries: list[dict],
                   now: datetime.datetime | None = None) -> Path:
    now = now or datetime.datetime.now()
    return _append(save_dir, "".join(format_qa_entry(e, now) for e in entries), now)
