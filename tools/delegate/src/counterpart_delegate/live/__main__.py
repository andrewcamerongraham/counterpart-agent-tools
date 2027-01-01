# SPDX-FileCopyrightText: 2026 The counterpart-agent-tools contributors
# SPDX-License-Identifier: MPL-2.0
"""Command line of the live check: `python -m counterpart_delegate.live`."""

import argparse
import json
import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from counterpart_delegate.live import concurrency, soak
from counterpart_delegate.live.client import FAILURES, Dg, LiveError
from counterpart_delegate.live.context import Context, Vendor, load_settings
from counterpart_delegate.live.results import Json, Result, Verdict, judge
from counterpart_delegate.live.scenarios import GROUPS, Group

DEFAULT_REPORTS = Path("evals/delegate/reports")

type Body = Callable[[Context], list[str]]


def _model(text: str) -> tuple[Vendor, str]:
    vendor, sep, model = text.partition("=")
    if not sep or not model:
        raise argparse.ArgumentTypeError(f"expected VENDOR=MODEL, got {text!r}")
    try:
        return Vendor(vendor), model
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"unknown vendor {vendor!r}") from exc


def parser() -> argparse.ArgumentParser:
    """Return the command-line parser."""
    p = argparse.ArgumentParser(
        prog="python -m counterpart_delegate.live", description=__doc__
    )
    p.add_argument(
        "--vendors-config", type=Path, help="JSON file with a `vendors` object"
    )
    p.add_argument(
        "--model", type=_model, action="append", default=[], metavar="VENDOR=MODEL"
    )
    p.add_argument("--reports", type=Path, default=DEFAULT_REPORTS)
    p.add_argument("--keep", action="store_true", help="keep the temporary run folders")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("scenarios", help="the per-vendor scenarios")
    s.add_argument("vendor", type=Vendor, choices=list(Vendor))
    s.add_argument("names", nargs="*", help="group names; default all")
    sub.add_parser("concurrency", help="S14: six helpers, two callers, three senders")
    k = sub.add_parser("soak", help="two-turn runs with supervisor kills")
    k.add_argument("runs_per_vendor", type=int)
    k.add_argument("parallel", type=int)
    return p


def select(names: list[str]) -> list[Group]:
    """Return the scenario groups named, or all of them; an unknown name is an error.

    Raises:
        LiveError: A name matches no group.
    """
    known = {g.name: g for g in GROUPS}
    unknown = [n for n in names if n not in known]
    if unknown:
        raise LiveError(f"unknown scenario group(s): {', '.join(unknown)}")
    return [known[n] for n in names] if names else list(GROUPS)


def run_groups(ctx: Context, groups: list[Group]) -> None:
    """Run scenario groups; a group that raises reports its error instead."""
    for group in groups:
        try:
            group.run(ctx)
        except FAILURES as exc:
            ctx.report(group.name, ok=False, error=repr(exc)[:300])


def write_report(
    reports: Path, label: str, results: list[Result], verdict: Verdict
) -> Path:
    """Write the results as JSON lines and a Markdown summary; return the summary."""
    reports.mkdir(parents=True, exist_ok=True)
    stem = reports / f"{time.strftime('%Y%m%dT%H%M%S')}-{label}"
    lines = [json.dumps(r.to_json()) for r in results]
    stem.with_suffix(".jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    rows = [f"| {r.scenario} | {'pass' if r.ok else 'FAIL'} |" for r in results]
    text = "\n".join(
        [
            f"# Live check: {label}",
            "",
            verdict.summary(),
            "",
            "| Scenario | Result |",
            "| --- | --- |",
            *rows,
            "",
        ]
    )
    summary = stem.with_suffix(".md")
    summary.write_text(text, encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    """Run one live check and return 0 only when every selected scenario passed."""
    args = parser().parse_args(argv)
    settings = load_settings(args.vendors_config, dict(args.model))
    vendor = Vendor(args.vendor) if args.command == "scenarios" else Vendor.CLAUDE
    label = f"scenarios-{vendor}" if args.command == "scenarios" else str(args.command)
    work = Path(tempfile.mkdtemp(prefix=f"dg-live-{label}-"))
    root = work / "runs"
    config = work / "config" / f"default-{vendor}.json"
    ctx = Context(Dg(root, config), vendor, settings, work)
    ctx.write_config("default")
    expected: list[str] = []
    try:
        match args.command:
            case "scenarios":
                groups = select(args.names)
                expected = [name for g in groups for name in g.produces]
                run_groups(ctx, groups)
            case "concurrency":
                expected = ["S14_concurrency"]
                result = concurrency.check(ctx)
                ctx.report(result.scenario, ok=result.ok, **result.detail)
            case "soak":
                jobs = soak.plan(args.runs_per_vendor)
                expected = [*soak.names(jobs), soak.KILLS]
                soak.check(ctx, jobs, args.parallel)
            case _:
                raise LiveError(f"unknown command {args.command}")
    except FAILURES as exc:
        ctx.report(label, ok=False, error=repr(exc)[:300])
    finally:
        try:
            cleanup = ctx.dg.stop_all()
            if not cleanup.clean:
                killed: list[Json] = list(cleanup.killed)
                errors: list[Json] = list(cleanup.stop_errors)
                ctx.report(
                    "cleanup",
                    ok=False,
                    killed=killed,
                    stop_errors=errors,
                    kept=str(work),
                )
            elif not args.keep:
                shutil.rmtree(work, ignore_errors=True)
        finally:
            verdict = judge(expected, ctx.results)
            summary = write_report(args.reports, label, ctx.results, verdict)
            sys.stdout.write(f"{verdict.summary()}\nreport: {summary}\n")
    return verdict.exit_code()


if __name__ == "__main__":
    sys.exit(main())
