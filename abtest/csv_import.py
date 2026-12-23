"""CSV import of daily results with forgiving header aliases.

Expected columns (aliases in brackets):
    date [day], variant [variation, group, arm],
    visitors [sessions, users, traffic, n],
    conversions [goals, orders, signups, converted],
    revenue [sales, value, amount]          (optional)

Bad rows never abort the import: each one is reported with its line
number and reason, and every good row is still imported.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from .store import upsert_result

ALIASES = {
    "date": {"date", "day"},
    "variant": {"variant", "variation", "group", "arm", "version"},
    "visitors": {"visitors", "sessions", "users", "traffic", "n", "views"},
    "conversions": {"conversions", "goals", "orders", "signups",
                    "converted", "purchases", "leads"},
    "revenue": {"revenue", "sales", "value", "amount", "income"},
}
REQUIRED = ("date", "variant", "visitors", "conversions")


def _map_headers(fieldnames: list[str] | None) -> dict[str, str]:
    """Map canonical field -> actual CSV header, or raise with guidance."""
    if not fieldnames:
        raise ValueError("CSV file is empty or has no header row")
    lookup = {h.strip().lower().replace(" ", "_"): h for h in fieldnames if h}
    mapping: dict[str, str] = {}
    for canonical, aliases in ALIASES.items():
        for alias in aliases:
            if alias in lookup:
                mapping[canonical] = lookup[alias]
                break
    missing = [f for f in REQUIRED if f not in mapping]
    if missing:
        raise ValueError(
            "CSV is missing required column(s): " + ", ".join(missing) +
            f". Found headers: {', '.join(fieldnames)}. "
            "Expected e.g.: date,variant,visitors,conversions,revenue")
    return mapping


def _parse_int(value: str, field: str) -> int:
    cleaned = str(value).strip().replace(",", "").replace(" ", "")
    try:
        return int(float(cleaned)) if "." in cleaned else int(cleaned)
    except (ValueError, TypeError):
        raise ValueError(f"{field} value {value!r} is not a number")


def _parse_money(value: str | None) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    cleaned = (str(value).strip().replace(",", "").replace("$", "")
               .replace("£", "").replace("€", ""))
    try:
        return float(cleaned)
    except ValueError:
        raise ValueError(f"revenue value {value!r} is not a number")


def import_csv_text(exp: dict, text: str) -> dict:
    """Import CSV text into an experiment. Returns an import summary."""
    reader = csv.DictReader(io.StringIO(text))
    mapping = _map_headers(reader.fieldnames)
    summary = {"imported": 0, "replaced": 0, "errors": []}
    for line_no, raw in enumerate(reader, start=2):  # line 1 is the header
        if raw is None or all(not (v or "").strip() for v in raw.values()):
            continue  # skip blank lines silently
        try:
            row = {
                "date": (raw.get(mapping["date"]) or "").strip(),
                "variant": (raw.get(mapping["variant"]) or "").strip(),
                "visitors": _parse_int(raw.get(mapping["visitors"], ""), "visitors"),
                "conversions": _parse_int(raw.get(mapping["conversions"], ""),
                                          "conversions"),
                "revenue": (_parse_money(raw.get(mapping["revenue"]))
                            if "revenue" in mapping else None),
            }
            replaced = upsert_result(exp, row)
            summary["replaced" if replaced else "imported"] += 1
        except (ValueError, KeyError) as exc:
            summary["errors"].append({"line": line_no, "error": str(exc)})
    return summary


def import_csv_file(exp: dict, path: str | Path) -> dict:
    text = Path(path).read_text(encoding="utf-8-sig")  # tolerate Excel BOM
    return import_csv_text(exp, text)
