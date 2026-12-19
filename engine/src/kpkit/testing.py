"""Test questions for a package (`kp test`): does the search find the right facts, and do answers improve between versions.

There are two kinds of question files, and they must not be mixed:

development  tests/fragor.yaml. Used while the package is improved; a question that fails leads to a change.
locked       any file listed in a SHA256 file next to it, such as tests/jamforelse/. Only used to compare versions.
             Whoever improves the package does not read it, so kp never prints its questions, only figures per category.

Each question: id, question, and as needed searches, facts, notes, outside, must, must_not, category. Other fields are allowed.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import random
import re
from pathlib import Path
from typing import Any

import yaml

from .query import search, search_notes

DEFAULT = Path("tests") / "fragor.yaml"
LOCK = "SHA256"
GRADES = ("ok", "partial", "fail")


class TestError(ValueError):
    __test__ = False  # not a test class for pytest


def read_cases(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise TestError(f"{path} finns inte")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    except yaml.YAMLError as exc:  # its own message quotes the line, and the file may be locked
        mark = getattr(exc, "problem_mark", None)
        raise TestError(f"{path}: ogiltig YAML" + (f" på rad {mark.line + 1}" if mark else "")) from None
    seen: set[str] = set()
    if not isinstance(data, list):
        raise TestError(f"{path}: filen ska vara en lista med frågor")
    for i, c in enumerate(data, start=1):
        if not isinstance(c, dict) or not c.get("id") or not c.get("question"):
            raise TestError(f"{path}: fråga {i} saknar id eller question")
        c["id"] = str(c["id"])
        for k in ("searches", "facts", "notes", "must", "must_not"):
            if c.get(k) is not None and not isinstance(c[k], list):
                raise TestError(f"{path}: fråga {i}: {k} ska vara en lista")
        if c["id"] in seen:
            raise TestError(f"{path}: ID {c['id']!r} förekommer mer än en gång")
        seen.add(c["id"])
    return data


# --- locked files -------------------------------------------------------------------------------

def locks(root: Path) -> list[dict[str, Any]]:
    """Every file under tests/ that a SHA256 file locks, and whether it is unchanged."""
    out = []
    for lock in sorted((root / "tests").rglob(LOCK)):
        for line in lock.read_text(encoding="utf-8").splitlines():
            if m := re.match(r"^([0-9a-f]{64})\s+\*?(.+)$", line.strip()):
                f = lock.parent / m.group(2)
                state = "missing" if not f.exists() else "same" if hashlib.sha256(f.read_bytes()).hexdigest() == m.group(1) else "changed"
                out.append({"file": f.relative_to(root).as_posix(), "state": state, "sha256": m.group(1)})
    return out


def is_locked(root: Path, path: Path) -> bool:
    """Whether it is a locked file, also under another spelling, through a link or as a copy."""
    if not path.exists():
        return False
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return any(x["sha256"] == digest or (f := root / x["file"]).exists() and f.samefile(path) for x in locks(root))


def lock(root: Path, path: Path) -> str:
    """Lock a question file. A lock is never renewed: a changed set of questions is a new file with a new name."""
    read_cases(path)
    path = path.resolve()
    if not path.is_relative_to((root / "tests").resolve()):
        raise TestError("filen ska ligga under paketets tests/")
    if path == (root / DEFAULT).resolve():
        raise TestError("utvecklingsfrågorna ska inte låsas. Lägg jämförelsefrågorna i en egen mapp, till exempel tests/jamforelse/")
    for x in locks(root):
        if (root / x["file"]).resolve() == path:
            if x["state"] == "same":
                return "already"
            raise TestError(f"{x['file']} är redan låst och har ändrats. Återställ den, eller spara de nya frågorna i en ny fil")
    with (path.parent / LOCK).open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n")
    return "locked"


# --- search -------------------------------------------------------------------------------------

def _ranks(export: dict[str, Any], today: dt.date, query: str, wanted: list[str]) -> list[int | None]:
    ids = [f["id"] for f in search(export, today, query)]
    pos = {i: n for n, i in enumerate(ids, start=1)}
    return [pos.get(w) for w in wanted]


def _figures(rows: list[list[int | None]]) -> dict[str, float] | None:
    if not rows:
        return None
    share = lambda n: sum(sum(1 for r in row if r and r <= n) / len(row) for row in rows) / len(rows)  # noqa: E731
    return {"searches": len(rows), "recall_5": round(share(5), 3), "recall_10": round(share(10), 3),
            "mrr": round(sum(1 / min((r for r in row if r), default=10**9) for row in rows) / len(rows), 3)}


def run(export: dict[str, Any], cases: list[dict[str, Any]], today: dt.date, top: int = 10) -> dict[str, Any]:
    """A question passes when its searches together show all its facts among the top hits. A fact that a hit builds on
    counts: the reader gets its id there. The figures also cover the question itself as the query."""
    facts = {f["id"]: f for f in export["facts"]}
    notes = {n["id"] for n in [*export["open_questions"], *export["conflicts"]]}
    results, by_search, by_question = [], [], []
    for c in cases:
        want, want_notes = list(c.get("facts") or []), list(c.get("notes") or [])
        unknown = [i for i in want if i not in facts] + [i for i in want_notes if i not in notes]
        row: dict[str, Any] = {"id": c["id"], "missing": [], "missing_notes": [], "unknown": unknown}
        if (want or want_notes) and not unknown:
            queries = c.get("searches") or [c["question"]]
            seen: set[str] = set()
            seen_notes: set[str] = set()
            for q in queries:
                hits = search(export, today, q)[:top]
                seen |= {f["id"] for f in hits} | {r for f in hits for r in f.get("builds_on") or []}
                seen_notes |= {n["id"] for n in search_notes(export, q)} | {n for f in hits for n in f["conflicts"] + f["open_questions"]}
                if want and c.get("searches"):
                    by_search.append(_ranks(export, today, q, want))
            if want:
                by_question.append(_ranks(export, today, c["question"], want))
            row["missing"] = [i for i in want if i not in seen]
            row["missing_notes"] = [i for i in want_notes if i not in seen_notes]
        elif not unknown and not c.get("outside"):
            row["nothing_expected"] = True
        row["ok"] = not (unknown or row["missing"] or not want and row["missing_notes"])
        results.append(row)
    return {"cases": len(results), "with_facts": sum(1 for c in cases if c.get("facts") or c.get("notes")), "ok": sum(r["ok"] for r in results), "top": top, "searches": _figures(by_search),
            "questions": _figures(by_question), "results": results}


def render(r: dict[str, Any], secret: bool = False) -> str:
    n, failed = r["with_facts"], r["cases"] - r["ok"]
    lines = [f"{n - failed} av {n} frågor med angivna uppgifter hittar dem bland de {r['top']} första träffarna."
             if n else "Ingen fråga anger facts, så sökningen är inte provad."]
    if r["cases"] > n:
        lines.append(f"{r['cases'] - n} {'fråga' if r['cases'] - n == 1 else 'frågor'} saknar angivna uppgifter och prövas bara genom svaren (kp test questions).")
    for key, label in (("searches", "Angivna sökningar"), ("questions", "Hela frågan som sökning")):
        if f := r[key]:
            lines.append(f"{label} ({f['searches']}): {f['recall_5']:.0%} av uppgifterna bland de 5 första, {f['recall_10']:.0%} bland de 10 första, MRR {f['mrr']:.2f}")
    if secret:
        return "\n".join([*lines, "Låst frågefil: bara summor visas."]) + "\n"
    for x in r["results"]:
        if x["unknown"]:
            lines.append(f"FEL {x['id']}: okänt ID {', '.join(x['unknown'])}")
        if x["missing"]:
            lines.append(f"FEL {x['id']}: hittades inte: {', '.join(x['missing'])}")
        if x["missing_notes"]:
            lines.append(f"varning {x['id']}: källkonflikt eller öppen fråga syns inte: {', '.join(x['missing_notes'])}")
        if x.get("nothing_expected"):
            lines.append(f"varning {x['id']}: frågan anger varken facts, notes eller outside: true")
    return "\n".join(lines) + "\n"


# --- answers ------------------------------------------------------------------------------------

def questions_only(cases: list[dict[str, Any]], out: Path, parts: int = 1) -> list[Path]:
    """Files with only id and question, for the agents that answer: they must not see what a good answer has."""
    out.mkdir(parents=True, exist_ok=True)
    files = []
    parts = max(1, min(parts, len(cases)))
    for n in range(parts):
        f = out / (f"fragor-{n + 1}.yaml" if parts > 1 else "fragor.yaml")
        f.write_text(yaml.safe_dump([{"id": c["id"], "question": c["question"]} for c in cases[n::parts]],
                                    allow_unicode=True, sort_keys=False, width=200), encoding="utf-8", newline="\n")
        files.append(f)
    return files


def read_answers(paths: list[Path], ids: list[str]) -> dict[str, str]:
    """Answers in Markdown: one heading, ## <id>, per question. Other headings belong to the answer."""
    head = rf"^##[ \t]+`?({'|'.join(re.escape(i) for i in sorted(ids, key=len, reverse=True))})`?[ \t:]*$"
    out: dict[str, str] = {}
    for p in paths:
        for m in re.finditer(rf"(?ms){head}\n?(.*?)(?={head}|\Z)", p.read_text(encoding="utf-8")):
            out[m.group(1)] = m.group(2).strip()
    return out


GRADING = """# Bedömning av två svar per fråga

svar.md har två svar, A och B, per fråga, från olika underlag i slumpad ordning. Försök inte ta reda på vilket som är vilket.
Krav per fråga står i krav.yaml: must (ska finnas) och must_not (får inte finnas).

- Pröva varje krav för sig. Ett krav är uppfyllt om innebörden finns, oavsett ordval.
- ok: alla must uppfyllda och inget must_not brutet. partial: minst hälften uppfyllda och inget must_not brutet. fail: annars.
- Att underlaget inte räcker uppfyller bara ett krav som säger just det.
- Var lika sträng mot A och B. Belöna inte längd eller antal hänvisningar.
- better: vilket svar som är mest användbart för den som frågar.

Skriv en YAML-lista med en post per fråga och inget annat: {id, A: ok|partial|fail, B: ok|partial|fail, must_not_A: <antal brutna>, must_not_B: <antal brutna>, better: A|B|equal}
"""


def blind(cases: list[dict[str, Any]], a: dict[str, str], b: dict[str, str], out: Path, seed: int = 0) -> dict[str, Any]:
    """Mix two sets of answers so that graders cannot tell them apart. The key is a file of its own, outside the
    folder the graders are given."""
    missing = {n: [c["id"] for c in cases if c["id"] not in x] for n, x in (("a", a), ("b", b))}
    if missing["a"] or missing["b"]:
        raise TestError("svar saknas: " + "; ".join(f"{n}: {', '.join(v)}" for n, v in missing.items() if v))
    rnd = random.Random(seed or None)
    # What would tell the versions apart: release ids and counts of facts.
    scrub = lambda t: re.sub(r"\b(\d+)(?= uppgifter\b)", "N", re.sub(r"`?\b(?=[0-9a-f]*\d)[0-9a-f]{12}\b`?", "(utgåva)", t))  # noqa: E731
    key, text = {}, []
    for c in cases:
        first = rnd.random() < 0.5
        key[c["id"]] = "a" if first else "b"
        x, y = (a, b) if first else (b, a)
        text.append(f"# {c['id']}\n\nFråga: {c['question']}\n\n### Svar A\n\n{scrub(x[c['id']])}\n\n### Svar B\n\n{scrub(y[c['id']])}\n")
    folder = out / "bedomare"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "svar.md").write_text("\n".join(text), encoding="utf-8", newline="\n")
    (folder / "krav.yaml").write_text(yaml.safe_dump([{k: c[k] for k in ("id", "must", "must_not") if c.get(k)} for c in cases], allow_unicode=True,
                                                     sort_keys=False, width=200), encoding="utf-8", newline="\n")
    (folder / "INSTRUKTION.md").write_text(GRADING, encoding="utf-8", newline="\n")
    (out / "nyckel.json").write_text(json.dumps(key, indent=1) + "\n", encoding="utf-8", newline="\n")
    return {"questions": len(cases), "graders": str(folder), "key": str(out / "nyckel.json")}


def tally(cases: list[dict[str, Any]], key: dict[str, str], grades: list[list[dict[str, Any]]]) -> dict[str, Any]:
    """Sums per version, grader and category. Never per question."""
    empty = lambda: {"a": dict.fromkeys(GRADES, 0), "b": dict.fromkeys(GRADES, 0), "better": {"a": 0, "b": 0, "equal": 0}}  # noqa: E731
    if not all(isinstance(g, list) and all(isinstance(x, dict) for x in g) for g in grades) or set(key) != {c["id"] for c in cases}:
        raise TestError("nyckeln eller en bedömning har fel form, eller hör till en annan frågefil")
    grades = [[{**x, "id": str(x.get("id"))} for x in g] for g in grades]
    category = {c["id"]: c.get("category") or c.get("kind") or "övrigt" for c in cases}
    graders, cats, seen = [], {}, {}
    for n, g in enumerate(grades, start=1):
        if {x.get("id") for x in g} != set(category) or len(g) != len(category):
            raise TestError(f"bedömning {n} har inte exakt en post per fråga")
        total = empty() | {"must_not": {"a": 0, "b": 0}}
        for x in g:
            side = {"A": key[x["id"]], "B": "b" if key[x["id"]] == "a" else "a"}
            cat = cats.setdefault(category[x["id"]], {"questions": 0, **empty()})
            cat["questions"] += n == 1
            for s, v in side.items():
                if x.get(s) not in GRADES:
                    raise TestError(f"bedömning {n}: {s} ska vara {', '.join(GRADES)}")
                total[v][x[s]] += 1
                cat[v][x[s]] += 1
                total["must_not"][v] += int(x.get(f"must_not_{s}") or 0)
                seen.setdefault((x["id"], v), []).append(x[s])
            best = side.get(x.get("better"), "equal")
            total["better"][best] += 1
            cat["better"][best] += 1
        graders.append(total)
    agree = [len(set(v)) == 1 for v in seen.values()] if len(grades) > 1 else []
    return {"questions": len(category), "graders": graders, "categories": cats, "agreement": f"{sum(agree)} av {len(agree)}" if agree else None}


def render_tally(t: dict[str, Any]) -> str:
    row = lambda g: f"{g['ok']} godkända, {g['partial']} delvis, {g['fail']} underkända"  # noqa: E731
    lines = [f"{t['questions']} frågor. a och b är svaren i den ordning de gavs till kp test blind."]
    for n, g in enumerate(t["graders"], start=1):
        lines += [f"Bedömare {n}:", f"  a: {row(g['a'])}, {g['must_not']['a']} brutna förbud", f"  b: {row(g['b'])}, {g['must_not']['b']} brutna förbud",
                  f"  mest användbart: a {g['better']['a']}, b {g['better']['b']}, lika {g['better']['equal']}"]
    if t["agreement"]:
        lines.append(f"Samma betyg från alla bedömare: {t['agreement']}")
    lines.append("Per kategori (alla bedömare tillsammans):")
    lines += [f"  {c} ({v['questions']} frågor): a {row(v['a'])}; b {row(v['b'])}" for c, v in sorted(t["categories"].items())]
    return "\n".join(lines) + "\n"
