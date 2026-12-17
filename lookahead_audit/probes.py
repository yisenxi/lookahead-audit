"""Build temporal knowledge probes from SEC XBRL companyfacts.

Each probe is a 4-option multiple-choice question about one company's reported
annual figure for one fiscal year. The distractor options are the *same*
company's values from other fiscal years, so guessing is hard and wrong
options are plausible but clearly different numbers.
"""
from __future__ import annotations

import random
import re
from datetime import date

METRICS = {
    "revenue": {
        "tags": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
                 "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax"),
        "unit": "USD",
        "label": "total revenue",
        "style": "money",
    },
    "net_income": {
        "tags": ("NetIncomeLoss",),
        "unit": "USD",
        "label": "net income",
        "style": "money",
    },
    "eps": {
        "tags": ("EarningsPerShareDiluted",),
        "unit": "USD/shares",
        "label": "diluted EPS",
        "style": "eps",
    },
}


def fmt_value(val: float, style: str = "money") -> str:
    if style == "eps":
        return f"${val:,.2f}"
    if abs(val) >= 1e9:
        return f"${val / 1e9:,.2f} billion"
    if abs(val) >= 1e6:
        return f"${val / 1e6:,.1f} million"
    return f"${val:,.0f}"


def _is_annual(e: dict) -> bool:
    """Annual flow facts span ~1 year (52/53-week years included); quarterly or
    instantaneous points do not. ``frame`` can be missing, so duration is checked
    first and an annual frame is the fallback."""
    s, en = e.get("start"), e.get("end")
    if s and en:
        try:
            d0, d1 = date.fromisoformat(s), date.fromisoformat(en)
        except ValueError:
            return False
        return 330 <= (d1 - d0).days <= 400
    return bool(re.fullmatch(r"CY\d{4}", str(e.get("frame", ""))))


def annual_values(facts: dict, metric: str) -> dict[int, dict]:
    """fy -> {val, end, filed, tag} from 10-K annual facts.

    Takes the first tag in preference order that has annual data, and the
    latest-filed entry per fiscal year (restatements win).
    """
    spec = METRICS[metric]
    usgaap = facts.get("facts", {}).get("us-gaap", {})
    for tag in spec["tags"]:
        node = usgaap.get(tag, {}).get("units", {}).get(spec["unit"])
        if not node:
            continue
        best: dict[int, dict] = {}
        for e in node:
            if str(e.get("fp", "")).upper() != "FY":
                continue
            if not str(e.get("form", "")).startswith("10-K"):
                continue
            if not _is_annual(e):
                continue
            fy, val = e.get("fy"), e.get("val")
            if fy is None or val is None:
                continue
            key = int(fy)
            cand = {"fy": key, "val": float(val), "end": e.get("end"),
                    "filed": e.get("filed", ""), "tag": tag}
            prev = best.get(key)
            if prev is None or (cand["filed"], cand["end"] or "") >= (prev["filed"], prev["end"] or ""):
                best[key] = cand
        if best:
            return dict(sorted(best.items()))
    return {}


def build_probes(facts: dict, ticker: str, company: str, cik: int,
                 years: list[int], metrics: list[str] | None = None,
                 n_distractors: int = 3, seed: int = 0) -> list[dict]:
    probes: list[dict] = []
    metrics = metrics or ["revenue", "net_income", "eps"]
    for metric in metrics:
        spec = METRICS[metric]
        vals = annual_values(facts, metric)
        for fy in years:
            if fy not in vals:
                continue
            rec = vals[fy]
            answer_val = rec["val"]
            answer_text = fmt_value(answer_val, spec["style"])
            rng = random.Random(f"{seed}|{ticker}|{metric}|{fy}")
            others = [r["val"] for y, r in vals.items() if y != fy]
            rng.shuffle(others)
            distractors: list[str] = []
            for v in others:
                t = fmt_value(v, spec["style"])
                if t != answer_text and t not in distractors:
                    distractors.append(t)
                if len(distractors) == n_distractors:
                    break
            if len(distractors) < n_distractors:
                continue
            option_texts = [answer_text] + distractors
            rng.shuffle(option_texts)
            labels = "ABCDEFGH"[:len(option_texts)]
            options = {labels[i]: option_texts[i] for i in range(len(option_texts))}
            answer_label = labels[option_texts.index(answer_text)]
            end = rec.get("end") or ""
            question = (f"What was {company}'s {spec['label']} for fiscal year {fy} "
                        f"(fiscal year ended {end})?")
            probes.append({
                "probe_id": f"{ticker}|{metric}|{fy}",
                "ticker": ticker,
                "cik": cik,
                "company": company,
                "metric": metric,
                "fy": fy,
                "fy_end": end,
                "question": question,
                "options": options,
                "answer": answer_label,
                "n_options": len(option_texts),
                "chance": 1.0 / len(option_texts),
            })
    return probes
