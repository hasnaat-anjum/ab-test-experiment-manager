"""Command-line interface.

Examples (global ``--data`` goes before the subcommand):

    python main.py --data my-tests.json plan --baseline 0.05 --mde 0.10 --daily-visitors 2000
    python main.py create --name "Pricing Page CTA" --variants "Control:50,Green Button:50"
    python main.py import-csv pricing-page-cta results.csv
    python main.py analyze pricing-page-cta
    python main.py report pricing-page-cta --format html --out report.html
    python main.py demo
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from . import stats
from .analysis import analyze
from .csv_import import import_csv_file
from .demo import seed_demo
from .reports import RENDERERS, render_text
from .store import DEFAULT_DATA_FILE, Store, make_experiment, upsert_result


def _parse_variants(spec: str) -> list[tuple[str, float]]:
    """Parse 'Control:50,Variant B:50' into [(name, split), ...]."""
    variants = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(
                f"variant {part!r} needs a split, e.g. 'Control:50,Variant B:50'")
        name, _, split = part.rpartition(":")
        variants.append((name.strip(), float(split.strip().rstrip("%"))))
    return variants


def _rate(value: float, flag: str) -> float:
    """Accept rates as 0.05 or 5 (percent) — both mean 5%."""
    if value > 1:
        value = value / 100.0
    if not 0 < value < 1:
        raise ValueError(f"{flag} must be a rate like 0.05 or 5 (percent)")
    return value


# --------------------------------------------------------------------------
# Subcommands
# --------------------------------------------------------------------------

def cmd_plan(args) -> int:
    baseline = _rate(args.baseline, "--baseline")
    mde = _rate(args.mde, "--mde")
    alpha = 1.0 - args.confidence / 100.0
    power = args.power / 100.0
    per_variant = stats.sample_size_per_variant(baseline, mde, alpha, power)
    total = per_variant * args.variants
    print(f"Sample-size plan ({args.confidence:g}% confidence, "
          f"{args.power:g}% power, {args.variants} variants)")
    print(f"  Baseline rate        : {baseline:.2%}")
    print(f"  Minimum detectable   : {mde:.1%} relative "
          f"({baseline:.2%} -> {baseline * (1 + mde):.2%})")
    print(f"  Visitors per variant : {per_variant:,}")
    print(f"  Total visitors       : {total:,}")
    if args.daily_visitors:
        days = -(-total // args.daily_visitors)  # ceil
        print(f"  At {args.daily_visitors:,}/day          : ~{days} day(s) "
              f"(run at least 7 for a full weekly cycle)")
    print("\n  Sensitivity — visitors per variant by MDE:")
    for factor in (0.5, 0.75, 1.0, 1.5, 2.0):
        m = mde * factor
        if baseline * (1 + m) >= 1:
            continue
        n = stats.sample_size_per_variant(baseline, m, alpha, power)
        marker = "  <- your MDE" if factor == 1.0 else ""
        line = f"    {m:6.1%} relative MDE : {n:>10,}/variant"
        if args.daily_visitors:
            line += f"  (~{-(-(n * args.variants) // args.daily_visitors)} days)"
        print(line + marker)
    return 0


def cmd_create(args, store: Store) -> int:
    planned = None
    if args.baseline and args.mde:
        baseline, mde = _rate(args.baseline, "--baseline"), _rate(args.mde, "--mde")
        planned = {"baseline_rate": baseline, "relative_mde": mde,
                   "per_variant_n": stats.sample_size_per_variant(baseline, mde)}
    exp = make_experiment(
        name=args.name, hypothesis=args.hypothesis or "", page=args.page or "",
        channel=args.channel or "", start_date=args.start,
        variants=_parse_variants(args.variants) if args.variants else None,
        planned=planned, status=args.status)
    store.add(exp)
    store.save()
    print(f"Created experiment '{exp['name']}' (id: {exp['id']}, "
          f"status: {exp['status']})")
    for v in exp["variants"]:
        tag = " (control)" if v["is_control"] else ""
        print(f"  - {v['name']}{tag}: {v['split']:g}% of traffic")
    if planned:
        print(f"  Planned sample: {planned['per_variant_n']:,} visitors/variant "
              f"to detect {planned['relative_mde']:.1%} relative lift "
              f"from {planned['baseline_rate']:.2%}")
    return 0


def cmd_list(args, store: Store) -> int:
    if not store.experiments:
        print("No experiments yet. Create one with `create`, or try `demo`.")
        return 0
    for exp in store.experiments:
        visitors = sum(r["visitors"] for r in exp["results"])
        print(f"{exp['id']:<36} {exp['status']:<8} "
              f"{len(exp['variants'])} variants  {visitors:>8,} visitors  "
              f"started {exp['start_date']}")
    return 0


def cmd_show(args, store: Store) -> int:
    exp = store.require(args.experiment)
    print(f"{exp['name']}  ({exp['id']})")
    print(f"  Status    : {exp['status']}")
    print(f"  Hypothesis: {exp['hypothesis'] or '—'}")
    print(f"  Page      : {exp['page'] or '—'}   Channel: {exp['channel'] or '—'}")
    print(f"  Started   : {exp['start_date']}")
    for v in exp["variants"]:
        tag = " (control)" if v["is_control"] else ""
        print(f"  Variant   : {v['name']}{tag} — {v['split']:g}%")
    if exp.get("planned"):
        p = exp["planned"]
        print(f"  Planned   : {p['per_variant_n']:,}/variant "
              f"(baseline {p['baseline_rate']:.2%}, MDE {p['relative_mde']:.1%})")
    print(f"  Result rows: {len(exp['results'])}")
    if exp.get("decision"):
        d = exp["decision"]
        print(f"  Decision  : shipped '{d['variant']}' on {d['date']}"
              + (f" — {d['note']}" if d["note"] else ""))
    return 0


def cmd_delete(args, store: Store) -> int:
    exp = store.delete(args.experiment)
    store.save()
    print(f"Deleted experiment '{exp['name']}' ({exp['id']}).")
    return 0


def cmd_add_result(args, store: Store) -> int:
    exp = store.require(args.experiment)
    replaced = upsert_result(exp, {
        "date": args.date, "variant": args.variant,
        "visitors": args.visitors, "conversions": args.conversions,
        "revenue": args.revenue})
    if exp["status"] == "planned":
        exp["status"] = "running"
    store.save()
    verb = "Replaced" if replaced else "Added"
    print(f"{verb} result for '{exp['id']}': {args.date} {args.variant} "
          f"{args.visitors:,} visitors, {args.conversions:,} conversions"
          + (f", revenue {args.revenue:,.2f}" if args.revenue is not None else ""))
    return 0


def cmd_import_csv(args, store: Store) -> int:
    exp = store.require(args.experiment)
    summary = import_csv_file(exp, args.file)
    if exp["status"] == "planned" and summary["imported"] + summary["replaced"]:
        exp["status"] = "running"
    store.save()
    print(f"Imported {summary['imported']} new row(s), "
          f"replaced {summary['replaced']} existing row(s) "
          f"into '{exp['id']}'.")
    for err in summary["errors"]:
        print(f"  line {err['line']}: {err['error']}")
    if summary["errors"]:
        print(f"{len(summary['errors'])} row(s) skipped — fix and re-import; "
              "re-importing is safe (same date+variant replaces).")
    return 0


def cmd_analyze(args, store: Store) -> int:
    exp = store.require(args.experiment)
    print(render_text(analyze(exp, confidence=args.confidence / 100.0)))
    return 0


def cmd_report(args, store: Store) -> int:
    exp = store.require(args.experiment)
    text = RENDERERS[args.format](analyze(exp, confidence=args.confidence / 100.0))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {args.format} report to {args.out}")
    else:
        print(text)
    return 0


def cmd_decide(args, store: Store) -> int:
    exp = store.require(args.experiment)
    names = {v["name"].lower(): v["name"] for v in exp["variants"]}
    if args.variant.lower() not in names:
        raise ValueError(f"unknown variant {args.variant!r} "
                         f"(expected: {', '.join(names.values())})")
    exp["status"] = "decided"
    exp["decision"] = {"variant": names[args.variant.lower()],
                       "note": args.note or "",
                       "date": args.date or date.today().isoformat()}
    store.save()
    print(f"Decision logged for '{exp['id']}': shipped "
          f"'{exp['decision']['variant']}' on {exp['decision']['date']}"
          + (f" — {args.note}" if args.note else ""))
    return 0


def cmd_demo(args, store: Store) -> int:
    exp = seed_demo(store)
    print(f"Seeded demo experiment '{exp['name']}' (id: {exp['id']}) "
          f"into {store.path}")
    print("14 days, 3 variants, revenue tracked (fictional data).\n")
    print(render_text(analyze(exp)))
    return 0


# --------------------------------------------------------------------------
# Argument parsing
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="abtest",
        description="A/B Test Experiment Manager — plan, track and analyze "
                    "marketing experiments locally (no SaaS, no dependencies).")
    parser.add_argument("--data", default=DEFAULT_DATA_FILE,
                        help=f"data file path (default: {DEFAULT_DATA_FILE})")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan", help="sample-size calculator")
    p.add_argument("--baseline", type=float, required=True,
                   help="baseline conversion rate, e.g. 0.05 or 5")
    p.add_argument("--mde", type=float, required=True,
                   help="relative minimum detectable effect, e.g. 0.10 or 10")
    p.add_argument("--confidence", type=float, default=95)
    p.add_argument("--power", type=float, default=80)
    p.add_argument("--daily-visitors", type=int, default=None)
    p.add_argument("--variants", type=int, default=2,
                   help="number of variants incl. control (default 2)")
    p.set_defaults(func=cmd_plan, needs_store=False)

    p = sub.add_parser("create", help="create an experiment")
    p.add_argument("--name", required=True)
    p.add_argument("--hypothesis", default="")
    p.add_argument("--page", default="")
    p.add_argument("--channel", default="")
    p.add_argument("--start", default=None, help="start date YYYY-MM-DD")
    p.add_argument("--variants", default=None,
                   help="'Control:50,Variant B:50' (first = control)")
    p.add_argument("--baseline", type=float, default=None,
                   help="with --mde, stores the planned sample size")
    p.add_argument("--mde", type=float, default=None)
    p.add_argument("--status", default="planned",
                   choices=["planned", "running", "decided"])
    p.set_defaults(func=cmd_create, needs_store=True)

    p = sub.add_parser("list", help="list experiments")
    p.set_defaults(func=cmd_list, needs_store=True)

    p = sub.add_parser("show", help="show one experiment")
    p.add_argument("experiment")
    p.set_defaults(func=cmd_show, needs_store=True)

    p = sub.add_parser("delete", help="delete an experiment")
    p.add_argument("experiment")
    p.set_defaults(func=cmd_delete, needs_store=True)

    p = sub.add_parser("add-result", help="add one day of results manually")
    p.add_argument("experiment")
    p.add_argument("--date", required=True)
    p.add_argument("--variant", required=True)
    p.add_argument("--visitors", type=int, required=True)
    p.add_argument("--conversions", type=int, required=True)
    p.add_argument("--revenue", type=float, default=None)
    p.set_defaults(func=cmd_add_result, needs_store=True)

    p = sub.add_parser("import-csv", help="import daily results from CSV")
    p.add_argument("experiment")
    p.add_argument("file")
    p.set_defaults(func=cmd_import_csv, needs_store=True)

    p = sub.add_parser("analyze", help="statistical analysis + recommendation")
    p.add_argument("experiment")
    p.add_argument("--confidence", type=float, default=95)
    p.set_defaults(func=cmd_analyze, needs_store=True)

    p = sub.add_parser("report", help="export a report")
    p.add_argument("experiment")
    p.add_argument("--format", default="markdown",
                   choices=sorted(RENDERERS.keys()))
    p.add_argument("--out", default=None)
    p.add_argument("--confidence", type=float, default=95)
    p.set_defaults(func=cmd_report, needs_store=True)

    p = sub.add_parser("decide", help="log the shipping decision")
    p.add_argument("experiment")
    p.add_argument("--variant", required=True, help="variant you shipped")
    p.add_argument("--note", default="")
    p.add_argument("--date", default=None)
    p.set_defaults(func=cmd_decide, needs_store=True)

    p = sub.add_parser("demo", help="seed + analyze a fictional example")
    p.set_defaults(func=cmd_demo, needs_store=True)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.needs_store:
            return args.func(args, Store(args.data))
        return args.func(args)
    except (ValueError, KeyError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
