"""Read a knowledge package from disk.

Layout (all paths relative to the package root, the folder with knowledge-package.yaml):

    knowledge-package.yaml        manifest
    sources.yaml                  source register
    facts/<fact-id>.md            one fact per file: YAML frontmatter + the statement as Markdown
    notes/open-questions.yaml     open questions (optional)
    notes/conflicts.yaml          source conflicts (optional)
    notes/watch.yaml              watch points for maintenance (optional)
    notes/searches.yaml           how the sources were searched for (optional)
    reviews/<fact-id>/<id>.json   human reviews, only ever added (optional)
    agent-reviews/<id>.json       independent reviews by AI agents, only ever added (optional)
"""

from __future__ import annotations

import datetime as dt
import json
import os
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

MANIFEST = "knowledge-package.yaml"


class PackageNotFound(FileNotFoundError):
    pass


def _normalise(value: Any) -> Any:
    """YAML dates become ISO strings, so the schema, the fingerprint and the export all see the same text."""
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _normalise(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalise(v) for v in value]
    return value


def parse_frontmatter(text: str, name: str) -> tuple[dict[str, Any], str]:
    if not text.startswith("---"):
        raise ValueError(f"{name}: filen börjar inte med '---' (YAML-frontmatter saknas)")
    parts = text[3:].split("\n---", 1)
    if len(parts) != 2:
        raise ValueError(f"{name}: avslutande '---' för frontmatter saknas")
    raw, rest = parts
    body = rest.split("\n", 1)[1] if "\n" in rest else ""
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ValueError(f"{name}: ogiltig YAML i frontmatter: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{name}: frontmatter är inte en mappning")
    return _normalise(data), body.strip()


def statement_text(body: str) -> str:
    """The statement as it is fingerprinted: trailing spaces and surplus blank lines do not count."""
    lines = [ln.rstrip() for ln in body.strip().splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln == "" and out and out[-1] == "":
            continue
        out.append(ln)
    return "\n".join(out)


@dataclass
class Fact:
    path: Path
    data: dict[str, Any]
    statement: str

    @property
    def id(self) -> str:
        return self.data.get("id", "")


@dataclass
class ReviewRecord:
    path: Path
    data: dict[str, Any]


@dataclass
class Package:
    root: Path
    manifest: dict[str, Any] = field(default_factory=dict)
    sources: list[dict[str, Any]] = field(default_factory=list)
    facts: dict[str, Fact] = field(default_factory=dict)
    open_questions: list[dict[str, Any]] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    watch: list[dict[str, Any]] = field(default_factory=list)
    searches: list[dict[str, Any]] = field(default_factory=list)
    reviews: list[ReviewRecord] = field(default_factory=list)
    agent_reviews: list[ReviewRecord] = field(default_factory=list)
    load_errors: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.manifest.get("id", "")

    def source_index(self) -> dict[str, dict[str, Any]]:
        return {s["id"]: s for s in self.sources if isinstance(s, dict) and "id" in s}

    def rel(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return str(path)


def find_package_root(start: Path | None = None) -> Path:
    """$KP_PACKAGE_DIR, else the nearest folder upwards from start (or cwd) with knowledge-package.yaml."""
    env = os.environ.get("KP_PACKAGE_DIR")
    if env and start is None:
        return Path(env).resolve()
    base = (start or Path.cwd()).resolve()
    for parent in [base, *base.parents]:
        if (parent / MANIFEST).exists():
            return parent
    raise PackageNotFound(f"hittar ingen {MANIFEST} i {base} eller någon överordnad mapp")


def _load_yaml(path: Path, errors: list[str], root: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        errors.append(f"{path.relative_to(root)}: ogiltig YAML: {exc}")
        return default
    return default if data is None else _normalise(data)


def load_package(root: Path) -> Package:
    root = root.resolve()
    pkg = Package(root=root)
    if not (root / MANIFEST).exists():
        raise PackageNotFound(f"{root / MANIFEST} finns inte")
    pkg.manifest = _load_yaml(root / MANIFEST, pkg.load_errors, root, {})
    pkg.sources = _load_yaml(root / "sources.yaml", pkg.load_errors, root, [])
    pkg.open_questions = _load_yaml(root / "notes" / "open-questions.yaml", pkg.load_errors, root, [])
    pkg.conflicts = _load_yaml(root / "notes" / "conflicts.yaml", pkg.load_errors, root, [])
    pkg.watch = _load_yaml(root / "notes" / "watch.yaml", pkg.load_errors, root, [])
    pkg.searches = _load_yaml(root / "notes" / "searches.yaml", pkg.load_errors, root, [])

    for path in sorted((root / "facts").glob("*.md")) if (root / "facts").is_dir() else []:
        try:
            data, body = parse_frontmatter(path.read_text(encoding="utf-8"), str(path.relative_to(root)))
        except ValueError as exc:
            pkg.load_errors.append(str(exc))
            continue
        fact = Fact(path=path, data=data, statement=statement_text(body))
        fid = fact.id
        if fid in pkg.facts:
            pkg.load_errors.append(f"{path.relative_to(root)}: uppgifts-ID {fid!r} finns redan i {pkg.rel(pkg.facts[fid].path)}")
            continue
        pkg.facts[fid or path.stem] = fact

    agent_schema = Draft202012Validator(load_schema("agent-review.schema.json"))
    for folder, into in (("reviews", pkg.reviews), ("agent-reviews", pkg.agent_reviews)):
        for path in sorted((root / folder).rglob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if folder == "agent-reviews" and (err := next(agent_schema.iter_errors(data), None)):
                    pkg.load_errors.append(f"{path.relative_to(root)}: {'/'.join(map(str, err.absolute_path)) or '(rot)'}: {err.message}")
                    continue
                into.append(ReviewRecord(path=path, data=data))
            except json.JSONDecodeError as exc:
                pkg.load_errors.append(f"{path.relative_to(root)}: ogiltig JSON: {exc}")
    return pkg


def load_schema(name: str) -> dict[str, Any]:
    return json.loads(resources.files("kpkit").joinpath("schemas", name).read_text(encoding="utf-8"))
