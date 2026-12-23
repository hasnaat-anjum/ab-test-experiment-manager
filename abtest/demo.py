"""Built-in demo: a realistic (fully fictional) landing-page headline test.

14 days, 3 variants, revenue tracked. Data is generated with a fixed
seed, so every run of ``demo`` produces identical numbers.
"""

from __future__ import annotations

import random
from datetime import date, timedelta

from . import stats
from .store import Store, make_experiment, upsert_result

DEMO_ID = "landing-page-headline-test"

# True conversion rates baked into the fictional data:
# control 4.8%, benefit-led headline 5.9% (the winner), discount 4.5%.
_TRUE_RATES = {"Control": 0.048, "Benefit Headline": 0.059,
               "Discount Headline": 0.045}
_AVG_ORDER_VALUE = 49.0


def build_demo_experiment() -> dict:
    planned_n = stats.sample_size_per_variant(0.048, 0.15, alpha=0.05, power=0.80)
    exp = make_experiment(
        name="Landing Page Headline Test",
        hypothesis=("A benefit-led headline ('Ship orders 2x faster') will "
                    "convert more paid-search visitors than the current "
                    "feature-led headline."),
        page="/landing", channel="Paid search",
        start_date="2026-12-01",
        variants=[("Control", 34), ("Benefit Headline", 33),
                  ("Discount Headline", 33)],
        planned={"baseline_rate": 0.048, "relative_mde": 0.15,
                 "per_variant_n": planned_n},
        status="running",
    )
    rng = random.Random(42)  # fixed seed -> reproducible demo
    start = date(2026, 12, 1)
    for day_offset in range(14):
        day = start + timedelta(days=day_offset)
        # Weekday traffic ~3,300/day total, weekends ~40% lower.
        base = 3300 if day.weekday() < 5 else 2000
        daily_total = int(base * rng.uniform(0.92, 1.08))
        for variant in exp["variants"]:
            name = variant["name"]
            visitors = int(daily_total * variant["split"] / 100
                           * rng.uniform(0.98, 1.02))
            conversions = sum(1 for _ in range(visitors)
                              if rng.random() < _TRUE_RATES[name])
            revenue = round(sum(rng.uniform(0.7, 1.3) * _AVG_ORDER_VALUE
                                for _ in range(conversions)), 2)
            upsert_result(exp, {"date": day.isoformat(), "variant": name,
                                "visitors": visitors,
                                "conversions": conversions,
                                "revenue": revenue})
    return exp


def seed_demo(store: Store) -> dict:
    """Insert (or replace) the demo experiment in the store."""
    existing = store.get(DEMO_ID)
    if existing is not None:
        store.experiments.remove(existing)
    exp = build_demo_experiment()
    store.experiments.append(exp)
    store.save()
    return exp
