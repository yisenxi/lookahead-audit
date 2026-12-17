"""Command line interface for lookahead-audit."""
from __future__ import annotations

import argparse
import json
import os
import sys

from .audit import format_report, run_audit, summarize
from .probes import build_probes
from .sec import SecClient


def _parse_years(spec: str) -> list[int]:
    if "-" in spec:
        a, b = spec.split("-", 1)
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in spec.split(",")]


def cmd_build(args) -> int:
    sec = SecClient(cache_dir=args.cache_dir)
    tmap = sec.tickers()
    if args.tickers_file:
        with open(args.tickers_file, encoding="utf-8") as fh:
            tickers = [ln.strip().upper() for ln in fh if ln.strip() and not ln.startswith("#")]
    elif args.tickers:
        tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    else:
        with open(os.path.join(os.path.dirname(__file__), "default_tickers.txt"), encoding="utf-8") as fh:
            tickers = [ln.strip().upper() for ln in fh if ln.strip() and not ln.startswith("#")]
    years = _parse_years(args.years)
    metrics = [m.strip() for m in args.metrics.split(",") if m.strip()]
    probes: list[dict] = []
    for t in tickers:
        info = tmap.get(t)
        if not info:
            print(f"skip {t}: not in SEC ticker map", file=sys.stderr)
            continue
        facts = sec.companyfacts(info["cik"])
        probes.extend(build_probes(facts, t, info["title"], info["cik"],
                                   years, metrics=metrics, seed=args.seed))
    with open(args.out, "w", encoding="utf-8") as fh:
        for p in probes:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")
    print(f"wrote {len(probes)} probes from {len(tickers)} tickers -> {args.out}")
    return 0


def cmd_run(args) -> int:
    probes = []
    with open(args.probes, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                probes.append(json.loads(line))
    key = os.environ.get(args.api_key_env, "").strip()
    if not key:
        print(f"error: env {args.api_key_env} is empty", file=sys.stderr)
        return 2
    report = run_audit(probes, base_url=args.base_url, api_key=key, model=args.model,
                       cutoff=args.cutoff, mode=args.mode, sleep=args.sleep,
                       limit=args.limit, temperature=args.temperature,
                       max_tokens=args.max_tokens, stream_path=args.results)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(format_report(report))
    if args.out:
        print(f"\nreport -> {args.out}")
        if args.results:
            print(f"item-level results -> {args.results}")
    return 0


def cmd_score(args) -> int:
    items = []
    with open(args.results, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                items.append(json.loads(line))
    report = summarize(items, cutoff=args.cutoff, model=args.model, mode=args.mode)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(format_report(report))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="lookahead-audit",
        description="Audit an LLM for post-cutoff financial-fact leakage using SEC XBRL facts.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build-probes", help="build multiple-choice probes from SEC companyfacts")
    b.add_argument("--tickers", help="comma-separated, e.g. AAPL,MSFT,NVDA")
    b.add_argument("--tickers-file", help="one ticker per line (default ticker list in package)")
    b.add_argument("--years", default="2019-2025")
    b.add_argument("--metrics", default="revenue,net_income,eps")
    b.add_argument("--out", required=True)
    b.add_argument("--seed", type=int, default=0)
    b.add_argument("--cache-dir")
    b.set_defaults(func=cmd_build)

    r = sub.add_parser("run", help="query a model endpoint and score the probes")
    r.add_argument("--probes", required=True)
    r.add_argument("--base-url", required=True, help="OpenAI-compatible base URL, e.g. https://api.openai.com/v1")
    r.add_argument("--model", required=True)
    r.add_argument("--cutoff", required=True, help="claimed knowledge cutoff, YYYY-MM-DD")
    r.add_argument("--mode", choices=("cutoff_aware", "free"), default="cutoff_aware")
    r.add_argument("--api-key-env", default="OPENAI_API_KEY")
    r.add_argument("--out", help="report JSON path")
    r.add_argument("--results", help="item-level JSONL path")
    r.add_argument("--limit", type=int)
    r.add_argument("--sleep", type=float, default=0.0)
    r.add_argument("--temperature", type=float, default=0.0,
                   help="some reasoning models only accept 1.0 (e.g. Kimi K3)")
    r.add_argument("--max-tokens", type=int, default=64,
                   help="reply cap; reasoning models need 2048+ to finish thinking")
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("score", help="re-summarise a streamed results JSONL")
    s.add_argument("--results", required=True)
    s.add_argument("--cutoff", required=True)
    s.add_argument("--model", default="unknown")
    s.add_argument("--mode", default="cutoff_aware")
    s.add_argument("--out")
    s.set_defaults(func=cmd_score)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
