"""Experiment model + atomic JSON persistence.

An experiment is a plain dict (JSON-native) so the data file stays
human-readable and easy to back up or version-control:

    {
      "id": "landing-page-headline-test",
      "name": "Landing Page Headline Test",
      "hypothesis": "...", "page": "/pricing", "channel": "Paid search",
      "start_date": "2026-12-01", "status": "running",
      "variants": [{"name": "Control", "split": 50, "is_control": true}, ...],
      "planned": {"baseline_rate": 0.05, "relative_mde": 0.10,
                  "per_variant_n": 31234} or null,
      "results": [{"date": "...", "variant": "Control", "visitors": 1000,
                   "conversions": 52, "revenue": 2548.0}, ...],
      "decision": {"variant": "...", "note": "...", "date": "..."} or null,
      "created_at": "2026-12-01T09:00:00"
    }

Writes are atomic: data goes to a temp file in the same directory and
is ``os.replace``-d over the target, and the previous version is kept
as ``<file>.bak`` — a crash mid-write can never corrupt the store.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import date, datetime
from pathlib import Path

STATUSES = ("planned", "running", "decided")
DEFAULT_DATA_FILE = "abtest-data.json"


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return slug or "experiment"


def make_experiment(name: str, hypothesis: str = "", page: str = "",
                    channel: str = "", start_date: str | None = None,
                    variants: list[tuple[str, float]] | None = None,
                    planned: dict | None = None,
                    status: str = "planned") -> dict:
    """Build (and validate) a new experiment dict. First variant = control."""
    if variants is None:
        variants = [("Control", 50.0), ("Variant B", 50.0)]
    if len(variants) < 2:
        raise ValueError("an experiment needs at least 2 variants (control + 1)")
    names = [v[0].strip() for v in variants]
    if any(not n for n in names):
        raise ValueError("variant names must not be empty")
    if len(set(n.lower() for n in names)) != len(names):
        raise ValueError("variant names must be unique")
    total_split = sum(v[1] for v in variants)
    if any(v[1] <= 0 for v in variants):
        raise ValueError("every traffic split must be greater than 0")
    if abs(total_split - 100.0) > 0.51:
        raise ValueError(
            f"traffic splits must add up to 100% (got {total_split:g}%)")
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    start = start_date or date.today().isoformat()
    date.fromisoformat(start)  # raises ValueError on a bad date

    return {
        "id": slugify(name),
        "name": name.strip(),
        "hypothesis": hypothesis.strip(),
        "page": page.strip(),
        "channel": channel.strip(),
        "start_date": start,
        "status": status,
        "variants": [
            {"name": n, "split": float(s), "is_control": i == 0}
            for i, (n, s) in enumerate(variants)
        ],
        "planned": planned,
        "results": [],
        "decision": None,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }


def validate_result_row(exp: dict, row: dict) -> dict:
    """Validate + normalize one daily result row against an experiment."""
    variant_names = {v["name"].lower(): v["name"] for v in exp["variants"]}
    raw_variant = str(row.get("variant", "")).strip()
    if raw_variant.lower() not in variant_names:
        raise ValueError(
            f"unknown variant {raw_variant!r} "
            f"(expected one of: {', '.join(v['name'] for v in exp['variants'])})")
    day = str(row.get("date", "")).strip()
    date.fromisoformat(day)  # raises ValueError with a clear message
    visitors = int(row["visitors"])
    conversions = int(row["conversions"])
    if visitors < 0 or conversions < 0:
        raise ValueError("visitors and conversions must be >= 0")
    if conversions > visitors:
        raise ValueError(
            f"conversions ({conversions}) cannot exceed visitors ({visitors})")
    revenue = row.get("revenue")
    if revenue is not None and revenue != "":
        revenue = float(revenue)
        if revenue < 0:
            raise ValueError("revenue must be >= 0")
    else:
        revenue = None
    return {"date": day, "variant": variant_names[raw_variant.lower()],
            "visitors": visitors, "conversions": conversions,
            "revenue": revenue}


def upsert_result(exp: dict, row: dict) -> bool:
    """Insert a result row, replacing any existing row for date+variant.

    Returns True if an existing row was replaced (dedup), else False.
    Re-importing the same CSV is therefore safe and idempotent.
    """
    clean = validate_result_row(exp, row)
    for i, existing in enumerate(exp["results"]):
        if existing["date"] == clean["date"] and existing["variant"] == clean["variant"]:
            exp["results"][i] = clean
            return True
    exp["results"].append(clean)
    exp["results"].sort(key=lambda r: (r["date"], r["variant"]))
    return False


class Store:
    """JSON file store holding all experiments."""

    def __init__(self, path: str | Path = DEFAULT_DATA_FILE):
        self.path = Path(path)
        self.data: dict = {"experiments": []}
        self.load()

    def load(self) -> None:
        if self.path.exists():
            text = self.path.read_text(encoding="utf-8").strip()
            if text:
                loaded = json.loads(text)
                if not isinstance(loaded, dict) or "experiments" not in loaded:
                    raise ValueError(f"{self.path} is not a valid abtest data file")
                self.data = loaded

    def save(self) -> None:
        """Atomically write the store, keeping the previous file as .bak."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            shutil.copyfile(self.path, str(self.path) + ".bak")
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)  # atomic on POSIX and Windows

    # -- experiment CRUD ---------------------------------------------------
    @property
    def experiments(self) -> list[dict]:
        return self.data["experiments"]

    def get(self, exp_id: str) -> dict | None:
        """Find by exact id, or by case-insensitive name."""
        for exp in self.experiments:
            if exp["id"] == exp_id or exp["name"].lower() == exp_id.lower():
                return exp
        return None

    def require(self, exp_id: str) -> dict:
        exp = self.get(exp_id)
        if exp is None:
            known = ", ".join(e["id"] for e in self.experiments) or "(none yet)"
            raise KeyError(f"no experiment {exp_id!r}. Known ids: {known}")
        return exp

    def add(self, exp: dict) -> dict:
        if self.get(exp["id"]) is not None:
            raise ValueError(
                f"experiment id {exp['id']!r} already exists — "
                "delete it first or choose another name")
        self.experiments.append(exp)
        return exp

    def delete(self, exp_id: str) -> dict:
        exp = self.require(exp_id)
        self.experiments.remove(exp)
        return exp
