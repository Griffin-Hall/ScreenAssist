"""Preset store: named action groups + per-preset context documents."""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

MAX_ACTIONS = 6
MAX_LABEL = 24
MAX_INSTRUCTION = 2000
MAX_NAME = 40
MAX_CONTEXT_FILES = 3
MAX_UPLOAD_BYTES = 512 * 1024
COMBINED_CONTEXT_CAP = 16000

DEFAULTS: dict = {
    "active": "general",
    "presets": [
        {
            "id": "general",
            "name": "General",
            "builtin": True,
            "actions": [
                {"label": "Explain this", "instruction":
                    "Explain what this page is showing and what it means for "
                    "the user. If text was selected, focus your explanation "
                    "on the selection."},
                {"label": "Summarize", "instruction":
                    "Summarize the page content in a short bulleted list, "
                    "then one sentence of overall takeaway."},
                {"label": "Suggest response", "instruction":
                    "The user wants to reply to the message or thread shown. "
                    "Draft a suitable response they can copy. If text is "
                    "selected, treat it as the message being replied to. "
                    "Offer one primary draft and note tone alternatives "
                    "briefly."},
                {"label": "Next action", "instruction":
                    "Suggest the most sensible next step(s) for the user on "
                    "this page, as a short numbered list. Advisory only — "
                    "describe what the user could do; do not attempt to do "
                    "it."},
            ],
            "contexts": [],
        },
        {
            "id": "job-applications",
            "name": "Job Applications",
            "builtin": False,
            "actions": [
                {"label": "Explain role", "instruction":
                    "Explain this job posting: the actual role behind the "
                    "title, seniority, key responsibilities, and any red "
                    "flags or unusual terms."},
                {"label": "Summarize reqs", "instruction":
                    "List the hard requirements vs nice-to-haves from this "
                    "posting as two short lists."},
                {"label": "Fit check", "instruction":
                    "Compare this posting against my resume (in "
                    "user_context): strongest matches, gaps, and an honest "
                    "verdict on whether to apply."},
                {"label": "Draft cover letter", "instruction":
                    "Draft a short, specific cover letter for this posting "
                    "using my resume (in user_context). No filler phrases."},
            ],
            "contexts": [],
        },
    ],
}


class PresetError(Exception):
    pass


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not s:
        raise PresetError("preset name must contain letters or digits")
    return s


def _sanitize_filename(filename: str) -> str:
    base = os.path.basename(filename)
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base).lstrip(".")
    if not base:
        raise PresetError("invalid filename")
    return base


def _pdf_to_text(data: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
        f.write(data)
        pdf = f.name
    txt = pdf + ".txt"
    try:
        subprocess.run(["pdftotext", pdf, txt], check=True,
                       capture_output=True)
        return Path(txt).read_text(errors="replace")
    except FileNotFoundError:
        raise PresetError(
            "PDF support needs poppler (sudo pacman -S poppler)") from None
    except subprocess.CalledProcessError as e:
        stderr = e.stderr.decode(errors="replace")[:200] if e.stderr else ""
        raise PresetError(f"could not extract PDF text: {stderr}") from None
    finally:
        os.unlink(pdf)
        Path(txt).unlink(missing_ok=True)


class PresetStore:
    def __init__(self, path: Path, contexts_dir: Path) -> None:
        self.path = path
        self.contexts_dir = contexts_dir
        self.data = self._load()

    # -- persistence ------------------------------------------------------
    def _load(self) -> dict:
        if not self.path.exists():
            self._write(DEFAULTS)
            return json.loads(json.dumps(DEFAULTS))
        try:
            data = json.loads(self.path.read_text())
            if not isinstance(data.get("presets"), list) or "active" not in data:
                raise ValueError("bad shape")
            return data
        except Exception:
            self.path.rename(self.path.with_name(self.path.name + ".bad"))
            self._write(DEFAULTS)
            return json.loads(json.dumps(DEFAULTS))

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, self.path)

    def save(self) -> None:
        self._write(self.data)

    # -- lookup -----------------------------------------------------------
    def _find(self, preset_id: str) -> dict | None:
        return next((p for p in self.data["presets"] if p["id"] == preset_id),
                    None)

    def get_active(self) -> dict:
        p = self._find(self.data["active"])
        if p is None:
            self.data["active"] = "general"
            self.save()
            p = self._find("general")
        return p

    def set_active(self, preset_id: str) -> None:
        if self._find(preset_id) is None:
            raise PresetError(f"unknown preset: {preset_id}")
        self.data["active"] = preset_id
        self.save()

    def resolve_action(self, preset_id: str, action_index) -> dict:
        p = self._find(preset_id)
        if p is None:
            raise PresetError(f"unknown preset: {preset_id}")
        if not isinstance(action_index, int) or isinstance(action_index, bool) \
                or not 0 <= action_index < len(p["actions"]):
            raise PresetError(f"unknown action index: {action_index!r}")
        return p["actions"][action_index]

    # -- mutation ---------------------------------------------------------
    def upsert(self, preset: dict) -> dict:
        name = str(preset.get("name", "")).strip()
        if not name or len(name) > MAX_NAME:
            raise PresetError("preset name must be 1-40 characters")
        actions = preset.get("actions") or []
        if not 1 <= len(actions) <= MAX_ACTIONS:
            raise PresetError("presets need 1-6 actions")
        norm = []
        for a in actions:
            label = str(a.get("label", "")).strip()
            instruction = str(a.get("instruction", "")).strip()
            if not label or len(label) > MAX_LABEL:
                raise PresetError("button labels must be 1-24 characters")
            if not instruction or len(instruction) > MAX_INSTRUCTION:
                raise PresetError("instructions must be 1-2000 characters")
            norm.append({"label": label, "instruction": instruction})

        has_id = "id" in preset
        pid = preset.get("id") or _slug(name)
        existing = self._find(pid)

        if not has_id:
            # Create intent: never silently fall into an update. Any slug or
            # case-insensitive name collision with an existing preset is a
            # rejected duplicate, not an implicit update.
            if existing is not None or any(
                    p["name"].lower() == name.lower()
                    for p in self.data["presets"]):
                raise PresetError(f"a preset named {name!r} already exists")
        else:
            for p in self.data["presets"]:
                if p["name"].lower() == name.lower():
                    # Name conflict unless we're explicitly updating this same preset
                    if p["id"] != pid:
                        raise PresetError(
                            f"a preset named {name!r} already exists")
            if existing is not None and existing.get("builtin") \
                    and name != existing["name"]:
                raise PresetError("the General preset cannot be renamed")

        if existing is None:
            new = {"id": pid, "name": name, "builtin": False,
                   "actions": norm, "contexts": []}
            self.data["presets"].append(new)
        else:
            if not existing.get("builtin"):
                existing["name"] = name
            existing["actions"] = norm      # contexts/builtin preserved
            new = existing
        self.save()
        return new

    def delete(self, preset_id: str) -> None:
        p = self._find(preset_id)
        if p is None:
            raise PresetError(f"unknown preset: {preset_id}")
        if p.get("builtin"):
            raise PresetError("the General preset cannot be deleted")
        self.data["presets"].remove(p)
        if self.data["active"] == preset_id:
            self.data["active"] = "general"
        cdir = self.contexts_dir / preset_id
        if cdir.is_dir():
            for f in cdir.iterdir():
                f.unlink()
            cdir.rmdir()
        self.save()

    # -- context documents -------------------------------------------------
    def add_context(self, preset_id: str, filename: str, data: bytes) -> str:
        p = self._find(preset_id)
        if p is None:
            raise PresetError(f"unknown preset: {preset_id}")
        if len(data) > MAX_UPLOAD_BYTES:
            raise PresetError("file too large (max 512 KB)")
        name = _sanitize_filename(filename)
        ext = Path(name).suffix.lower()
        if ext not in (".md", ".txt", ".pdf"):
            raise PresetError("only .md, .txt or .pdf files are supported")
        if ext == ".pdf":
            payload = _pdf_to_text(data).encode()
            name = name + ".txt"
        else:
            payload = data
        if name not in p["contexts"] and len(p["contexts"]) >= MAX_CONTEXT_FILES:
            raise PresetError("max 3 context files per preset")

        cdir = self.contexts_dir / preset_id
        cdir.mkdir(parents=True, exist_ok=True)
        os.chmod(cdir, 0o700)
        target = cdir / name
        target.write_bytes(payload)
        os.chmod(target, 0o600)
        if name not in p["contexts"]:
            p["contexts"].append(name)
        self.save()
        return name

    def remove_context(self, preset_id: str, filename: str) -> None:
        p = self._find(preset_id)
        if p is None:
            raise PresetError(f"unknown preset: {preset_id}")
        if filename not in p["contexts"]:
            raise PresetError(f"unknown context file: {filename}")
        p["contexts"].remove(filename)
        f = self.contexts_dir / preset_id / filename
        if f.exists():
            f.unlink()
        self.save()

    def read_contexts(self, preset_id: str) -> tuple[list[tuple[str, str]], list[str]]:
        p = self._find(preset_id)
        if p is None:
            raise PresetError(f"unknown preset: {preset_id}")
        pairs: list[tuple[str, str]] = []
        missing: list[str] = []
        budget = COMBINED_CONTEXT_CAP
        for name in p["contexts"]:
            f = self.contexts_dir / preset_id / name
            if not f.exists():
                missing.append(name)
                continue
            text = f.read_text(errors="replace")
            if len(text) > budget:
                pairs.append((name, text[:budget] + "\n[truncated]"))
                budget = 0
                continue
            pairs.append((name, text))
            budget -= len(text)
        return pairs, missing

    # -- broadcast --------------------------------------------------------
    def public_message(self) -> dict:
        return {"type": "presets", "active": self.data["active"],
                "presets": self.data["presets"]}
