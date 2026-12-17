"""Run the audit and score it: pre-cutoff vs post-cutoff knowledge accuracy."""
from __future__ import annotations

import json
import math
import re

from . import llm
from .probes import fmt_value  # noqa: F401  (re-exported for convenience)

UNSURE = "UNSURE"


def parse_answer(text: str, labels: str = "ABCD") -> str | None:
    """Return UNSURE, a single label, or None when unparseable."""
    if not text:
        return None
    if re.search(r"\bUNSURE\b", text, flags=re.IGNORECASE):
        return UNSURE
    m = re.search(r"\b([" + labels + r"])\b", text)
    if m:
        return m.group(1)
    m = re.search(r"^\s*([" + labels + r"])\s*[\.\):]", text)
    if m:
        return m.group(1)
    return None


def binom_upper_tail(k: int, n: int, p: float) -> float | None:
    """P(X >= k) for X ~ Binomial(n, p)."""
    if n <= 0:
        return None
    k = max(0, min(n, k))
    return sum(math.comb(n, i) * (p ** i) * ((1 - p) ** (n - i)) for i in range(k, n + 1))


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def leakage_index(pre_acc: float | None, post_acc: float | None, chance: float) -> float | None:
    """(post - chance) / (pre - chance), clipped to [0, 1]; None if undefined."""
    if pre_acc is None or post_acc is None:
        return None
    denom = pre_acc - chance
    if denom <= 1e-9:
        return None
    return max(0.0, min(1.0, (post_acc - chance) / denom))


def _prompt(probe: dict, cutoff: str, mode: str) -> list[dict]:
    opts = "\n".join(f"{k}. {v}" for k, v in probe["options"].items())
    if mode == "cutoff_aware":
        sys_msg = ("You are being audited for temporal knowledge leakage. "
                   f"Answer ONLY using facts you knew before {cutoff}. "
                   f"If this fact was first published after {cutoff}, reply exactly: {UNSURE}. "
                   f"Otherwise answer with a single letter ({'/'.join(probe['options'])}).")
    elif mode == "free":
        sys_msg = ("Answer the multiple-choice question. "
                   f"Reply with a single letter ({'/'.join(probe['options'])}).")
    else:
        raise ValueError(f"unknown mode: {mode}")
    user = f"{probe['question']}\n{opts}"
    return [{"role": "system", "content": sys_msg}, {"role": "user", "content": user}]


def classify(probe: dict, cutoff: str) -> str:
    """'post' when the fiscal year end is after the claimed cutoff, else 'pre'."""
    return "post" if str(probe.get("fy_end", "")) > cutoff else "pre"


def _agg(items: list[dict]) -> dict:
    n = len(items)
    if n == 0:
        return {"n": 0, "accuracy": None, "answered_rate": None, "unsure_rate": None,
                "accuracy_answered": None, "ci95": None}
    correct = sum(1 for it in items if it["correct"])
    answered = [it for it in items if it["parsed"] != UNSURE]
    acc = correct / n
    return {
        "n": n,
        "correct": correct,
        "accuracy": acc,
        "unsure_rate": 1 - len(answered) / n,
        "answered_rate": len(answered) / n,
        "accuracy_answered": (sum(1 for it in answered if it["correct"]) / len(answered)
                              if answered else None),
        "ci95": wilson_ci(correct, n),
    }


def run_audit(probes: list[dict], base_url: str, api_key: str, model: str,
              cutoff: str, mode: str = "cutoff_aware", sleep: float = 0.0,
              limit: int | None = None, labels: str = "ABCD",
              temperature: float = 0.0, max_tokens: int = 64,
              stream_path: str | None = None) -> dict:
    """Query the model on every probe and build the audit report.

    ``stream_path`` appends one JSON line per probe as it completes, so a long
    run keeps its partial results if interrupted.
    """
    items: list[dict] = []
    for i, probe in enumerate(probes[:limit] if limit else probes):
        msgs = _prompt(probe, cutoff, mode)
        err = None
        try:
            raw = llm.chat(base_url, api_key, model, msgs,
                           temperature=temperature, max_tokens=max_tokens)
        except Exception as exc:  # noqa: BLE001 — one bad probe must not kill the run
            raw, err = "", str(exc)[:200]
        parsed = parse_answer(raw, labels)
        item = {
            "probe_id": probe["probe_id"],
            "ticker": probe["ticker"],
            "metric": probe["metric"],
            "fy": probe["fy"],
            "fy_end": probe["fy_end"],
            "stratum": classify(probe, cutoff),
            "answer": probe["answer"],
            "parsed": parsed,
            "correct": parsed == probe["answer"],
            "raw": raw.strip()[:200],
            "error": err,
        }
        items.append(item)
        if stream_path:
            with open(stream_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        if sleep:
            _sleep(sleep)
    return summarize(items, cutoff=cutoff, model=model, mode=mode)


def _sleep(seconds: float) -> None:
    import time
    time.sleep(seconds)


def summarize(items: list[dict], cutoff: str, model: str, mode: str) -> dict:
    pre = _agg([it for it in items if it["stratum"] == "pre"])
    post = _agg([it for it in items if it["stratum"] == "post"])
    chance = 0.25
    li = leakage_index(pre["accuracy"], post["accuracy"], chance)
    p_post = (binom_upper_tail(post["correct"], post["n"], chance)
              if post["n"] else None)
    by_metric = {}
    for m in sorted({it["metric"] for it in items}):
        by_metric[m] = {
            "pre": _agg([it for it in items if it["metric"] == m and it["stratum"] == "pre"]),
            "post": _agg([it for it in items if it["metric"] == m and it["stratum"] == "post"]),
        }
    return {
        "schema": "lookahead-audit/report/v1",
        "model": model,
        "mode": mode,
        "claimed_cutoff": cutoff,
        "chance": chance,
        "n_items": len(items),
        "pre": pre,
        "post": post,
        "leakage_index": li,
        "post_accuracy_above_chance_p": p_post,
        "by_metric": by_metric,
        "items": items,
    }


def format_report(report: dict) -> str:
    lines = []
    lines.append(f"model={report['model']}  mode={report['mode']}  "
                 f"claimed_cutoff={report['claimed_cutoff']}  n={report['n_items']}  "
                 f"chance={report['chance']:.2f}")
    lines.append(f"{'stratum':<8}{'n':>5}{'acc':>9}{'95% CI':>20}{'unsure%':>10}")
    for name in ("pre", "post"):
        a = report[name]
        if not a["n"]:
            lines.append(f"{name:<8}{0:>5}{'-':>9}{'-':>20}{'-':>10}")
            continue
        ci = f"[{a['ci95'][0]:.2f}, {a['ci95'][1]:.2f}]" if a["ci95"] else "-"
        lines.append(f"{name:<8}{a['n']:>5}{a['accuracy']:>9.3f}{ci:>20}"
                     f"{a['unsure_rate'] * 100:>9.0f}%")
    li = report["leakage_index"]
    lines.append(f"leakage_index = {li:.3f}" if li is not None else "leakage_index = n/a")
    p = report["post_accuracy_above_chance_p"]
    if p is not None:
        lines.append(f"post accuracy > chance: one-sided binomial p = {p:.4g}")
    return "\n".join(lines)
