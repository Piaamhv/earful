"""Projects: folders for related episodes, like projects in Claude. Each project has
instructions that shape every episode made in it, and knowledge files (PDFs, notes)
that every episode can draw on. Stored next to the episodes, in .earful-projects/."""
from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from .config import episodes_dir

INDEX = "projects.json"


def _root(settings: dict) -> Path:
    path = episodes_dir(settings) / ".earful-projects"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load(settings: dict) -> list[dict]:
    f = _root(settings) / INDEX
    try:
        return json.loads(f.read_text()) if f.exists() else []
    except (OSError, json.JSONDecodeError):
        return []


def _save(settings: dict, items: list[dict]) -> None:
    f = _root(settings) / INDEX
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False))
    tmp.replace(f)


def _valid_id(pid: str) -> bool:
    return bool(re.fullmatch(r"[a-f0-9]{10}", pid or ""))


def knowledge_dir(settings: dict, pid: str) -> Path:
    path = _root(settings) / pid / "knowledge"
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_projects(settings: dict) -> list[dict]:
    items = _load(settings)
    for p in items:
        p["knowledge"] = list_knowledge(settings, p["id"])
    return items


def get_project(settings: dict, pid: str) -> dict | None:
    if not _valid_id(pid):
        return None
    for p in _load(settings):
        if p["id"] == pid:
            p["knowledge"] = list_knowledge(settings, pid)
            return p
    return None


def create_project(settings: dict, name: str, description: str = "", instructions: str = "") -> dict:
    items = _load(settings)
    project = {"id": uuid.uuid4().hex[:10], "name": name.strip() or "Untitled project", "description": description.strip(),
               "instructions": instructions.strip(), "created": datetime.now().isoformat(timespec="seconds")}
    items.append(project)
    _save(settings, items)
    project["knowledge"] = []
    return project


def update_project(settings: dict, pid: str, fields: dict) -> dict | None:
    items = _load(settings)
    for p in items:
        if p["id"] == pid:
            for key in ("name", "description", "instructions"):
                if key in fields:
                    p[key] = str(fields[key]).strip() or (p[key] if key == "name" else "")
            _save(settings, items)
            p["knowledge"] = list_knowledge(settings, pid)
            return p
    return None


def delete_project(settings: dict, pid: str) -> None:
    """Deletes the project and its knowledge. Its episodes are kept (they just leave the project)."""
    if not _valid_id(pid):
        return
    _save(settings, [p for p in _load(settings) if p["id"] != pid])
    shutil.rmtree(_root(settings) / pid, ignore_errors=True)


# ---------------------------------------------------------------- knowledge

def _safe_name(name: str) -> str:
    stem = re.sub(r"[^\w\-. ]+", "", Path(name).stem).strip() or "file"
    return stem[:80] + ".txt"


def list_knowledge(settings: dict, pid: str) -> list[dict]:
    if not _valid_id(pid):
        return []
    folder = _root(settings) / pid / "knowledge"
    if not folder.is_dir():
        return []
    return [{"name": f.name, "chars": f.stat().st_size} for f in sorted(folder.glob("*.txt"))]


def add_knowledge(settings: dict, pid: str, name: str, text: str) -> str:
    safe = _safe_name(name)
    (knowledge_dir(settings, pid) / safe).write_text(text)
    return safe


def remove_knowledge(settings: dict, pid: str, name: str) -> None:
    if _valid_id(pid) and re.fullmatch(r"[\w\-. ]+\.txt", name or ""):
        (knowledge_dir(settings, pid) / name).unlink(missing_ok=True)


def knowledge_sources(settings: dict, pid: str) -> list[tuple[str, str]]:
    """The project's knowledge as (label, text) pairs, ready to feed the writer."""
    if not _valid_id(pid):
        return []
    folder = _root(settings) / pid / "knowledge"
    return [(f"Project knowledge: {f.stem}", f.read_text(errors="replace")) for f in sorted(folder.glob("*.txt"))] if folder.is_dir() else []
