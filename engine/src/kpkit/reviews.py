"""Human reviews: append-only records in reviews/, and the import of exports from the review web app.

A review record is never changed after it is written. Its id is a hash of what the reviewer said about
which version of which fact, so importing the same export again finds the same ids and writes nothing.
The import never touches fact files: the review state is worked out from the records when the package
is built (rules.review_state).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from . import REVIEW_EXPORT_FORMAT, REVIEW_RECORD_FORMAT
from .loader import Package, load_schema

ID_FIELDS = ("fact_id", "fingerprint", "verdict", "comment", "reviewer", "reviewed_at")


def record_id(record: dict[str, Any]) -> str:
    from .rules import short_hash  # local import: rules imports loader only, keep the graph simple
    return short_hash({k: record.get(k, "") for k in ID_FIELDS})


def agent_review_id(record: dict[str, Any]) -> str:
    from .rules import short_hash
    return short_hash({k: v for k, v in record.items() if k != "id"})


def record_path(pkg: Package, record: dict[str, Any]) -> Path:
    return pkg.root / "reviews" / record["fact_id"] / f"{record['review_id']}.json"


def import_reviews(pkg: Package, export: dict[str, Any], today: dt.date, apply: bool = False) -> dict[str, Any]:
    """Check a review export against the package as it stands; with apply, write the new records.

    Each item lands in one group:
      new              will be (or was) written: the fingerprint matches the current fact
      already          the same review is already in reviews/ (a repeated import)
      needs_rereview   the fact or its source support has changed since the review; not written
      unknown          no fact with that id; not written
    All three verdicts (correct, wrong, unclear) are recorded. Only a matching 'correct' makes a fact
    human-approved, and that is decided when the package is built, not here.
    """
    from .rules import fingerprint, release_id  # avoid a cycle at import time

    errors = sorted(Draft202012Validator(load_schema("review-export.schema.json")).iter_errors(export), key=str)
    if errors:
        raise ValueError("filen är ingen giltig granskningsexport: " + "; ".join(e.message for e in errors[:3]))
    if export["format"] != REVIEW_EXPORT_FORMAT:
        raise ValueError(f"fel format {export['format']!r}")
    if export["package_id"] != pkg.id:
        raise ValueError(f"exporten gäller paketet {export['package_id']!r}, inte {pkg.id!r}")

    sources = pkg.source_index()
    current_fp = {fid: fingerprint(f, sources) for fid, f in pkg.facts.items()}
    existing = {r.data.get("review_id") for r in pkg.reviews}
    report: dict[str, Any] = {"new": [], "already": [], "needs_rereview": [], "unknown": [],
                              "package_id": pkg.id, "export_release_id": export["release_id"],
                              "current_release_id": release_id(pkg), "reviewer": export["reviewer"],
                              "exported_at": export["exported_at"], "applied": False}
    batch: dict[str, dict[str, Any]] = {}
    for item in export["items"]:
        rec = {
            "format": REVIEW_RECORD_FORMAT,
            "fact_id": item["fact_id"],
            "fingerprint": item["fingerprint"],
            "verdict": item["verdict"],
            "comment": (item.get("comment") or "").strip(),
            "reviewer": export["reviewer"].strip(),
            "reviewed_at": item["reviewed_at"],
            "release_id": export["release_id"],
            "imported_on": today.isoformat(),
        }
        rec["review_id"] = record_id(rec)
        fact = pkg.facts.get(rec["fact_id"])
        row = {"fact_id": rec["fact_id"], "verdict": rec["verdict"], "comment": rec["comment"],
               "reviewed_at": rec["reviewed_at"], "review_id": rec["review_id"],
               "title": fact.data.get("title") if fact else None}
        if fact is None:
            report["unknown"].append(row)
        elif rec["fingerprint"] != current_fp[rec["fact_id"]]:
            # Checked before 'already': a review of an older version must say that the fact has changed,
            # also when the same review was imported before the change (it then stays in the history).
            report["needs_rereview"].append({**row, "current_fingerprint": current_fp[rec["fact_id"]],
                                             "reviewed_fingerprint": rec["fingerprint"],
                                             "in_history": rec["review_id"] in existing})
        elif rec["review_id"] in existing or rec["review_id"] in batch:
            report["already"].append(row)
        else:
            batch[rec["review_id"]] = rec
            report["new"].append(row)

    if apply and batch:
        # Every record is complete before anything is written; records are new files, never overwrites.
        for rec in batch.values():
            path = record_path(pkg, rec)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        report["applied"] = True
    return report


VERDICT_SV = {"correct": "Stämmer", "wrong": "Fel", "unclear": "Oklart"}


def render_import(report: dict[str, Any], apply: bool) -> str:
    out = [f"Granskningsimport för {report['package_id']} – granskare {report['reviewer']}, exporterad {report['exported_at'][:10]}",
           f"Exporten gjordes mot utgåva {report['export_release_id']}; paketet är nu utgåva {report['current_release_id']}.", ""]
    if apply:
        out.append(f"{len(report['new'])} nya granskningsposter skrevs till reviews/. Kör `kp build` för att bygga nästa utgåva.")
    else:
        out.append(f"Torrkörning: {len(report['new'])} granskningsposter kan föras in. Kör igen med --apply för att skriva dem.")
    out.append("")
    groups = (("new", "Kan föras in" if not apply else "Införda"),
              ("already", "Redan införda (ingen ändring)"),
              ("needs_rereview", "Behöver granskas igen – uppgiften eller källstödet har ändrats sedan granskningen"),
              ("unknown", "Okända uppgifts-ID"))
    for key, title in groups:
        rows = report[key]
        if not rows:
            continue
        out.append(f"{title} ({len(rows)}):")
        for r in rows:
            line = f"  - {r['fact_id']}: {VERDICT_SV[r['verdict']]}"
            if r.get("title"):
                line += f" – {r['title']}"
            if r.get("in_history"):
                line += " (den tidigare granskningen finns kvar i historiken)"
            if r["comment"]:
                line += f"\n      Kommentar: {r['comment']}"
            out.append(line)
        out.append("")
    if report["new"] and any(r["verdict"] == "correct" for r in report["new"]):
        out.append("Bara bedömningen Stämmer på aktuell version ger status som mänskligt godkänd. Fel och Oklart sparas i historiken.")
    return "\n".join(out).rstrip() + "\n"
