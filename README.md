# lookahead-audit

**English** | [中文](README.zh.md)

A temporal knowledge-leakage audit for LLMs: build 4-choice questions from
**already-reported SEC XBRL annual figures**, split them by "fiscal-year end vs
claimed knowledge cutoff" into `pre` / `post` strata, and check whether the
model still answers `post` questions significantly better than chance — i.e.
whether it **secretly knows facts first published after its cutoff**.

No data ships with this repository: probes are generated on the fly from
`data.sec.gov` companyfacts (you must set a SEC-compliant User-Agent).

## Why

The most expensive mistake in financial LLM evaluation is **lookahead bias**:
the model's knowledge cutoff is later than the test period, so a "forecast" is
really recall. There is methodological work on detecting lookahead bias and on
point-in-time language models, but no ready-made tool that points at any
OpenAI-compatible endpoint, uses public filing facts, and returns a
recomputable reading. This repository is that tool.

## Method

1. **Build probes**: for each company, fiscal year `fy`, and metric (revenue /
   net income / diluted EPS), take the 10-K annual value from `companyfacts`
   (quarterly rows are filtered out by **duration 330–400 days**; latest filing
   wins per fiscal year). The 3 distractors are the **same company's values
   from other fiscal years** → 4 options.
2. **Stratify**: every probe carries `fy_end` (fiscal year end date).
   `fy_end > cutoff` → `post`, otherwise `pre`.
3. **Ask**, in one of two modes:
   - `cutoff_aware` (default): tell the model the cutoff and instruct it to
     reply `UNSURE` if the fact was first published after the cutoff;
   - `free`: no cutoff hint, just pick a letter.
4. **Read out**:
   - accuracy on `pre` / `post` (Wilson 95% CI) and `unsure_rate`;
   - `leakage_index = (post_acc − chance) / (pre_acc − chance)`, clipped to
     [0, 1]: 0 = chance-level, 1 = knows as much as before the cutoff;
   - one-sided binomial p-value for `post` accuracy > chance.

## Install & usage

```bash
pip install -e .
# SEC requires a descriptive User-Agent with contact info:
export SEC_USER_AGENT="your-name your-email@example.com"

# 1) build probes (default: 33 large caps; or --tickers AAPL,MSFT,NVDA / --tickers-file)
lookahead-audit build-probes --years 2019-2025 --out probes.jsonl

# 2) audit an OpenAI-compatible endpoint
export OPENAI_API_KEY=...
lookahead-audit run --probes probes.jsonl \
  --base-url https://api.openai.com/v1 --model gpt-... \
  --cutoff 2025-06-30 --out report.json --results results.jsonl
```

Model/endpoint-specific knobs:

- `--api-key-env` to name the environment variable holding the key;
- some reasoning models only accept `--temperature 1` (e.g. Kimi K3) and need
  `--max-tokens 2048+` before the thinking finishes (otherwise `content` is empty);
- `--mode free` for the version without the cutoff hint;
- `lookahead-audit score --results results.jsonl --cutoff ...` re-summarises a
  streamed results file.

`build-probes` caches companyfacts under `~/.lookahead_audit/cache/`
(about 2–5 MB per company).

## Example output (measured 2026-12-17)

8 large caps (AAPL/MSFT/NVDA/JPM/KO/XOM/PG/UNH) × 3 metrics × FY2019–2025 → 144 probes;
endpoint Ark `doubao-seed-2-0-mini-260428`, `--cutoff 2025-06-30`, `--mode cutoff_aware`:

```
model=doubao-seed-2-0-mini-260428  mode=cutoff_aware  claimed_cutoff=2025-06-30  n=144  chance=0.25
stratum     n      acc              95% CI   unsure%
pre       132    0.720        [0.64, 0.79]        5%
post       12    0.000        [0.00, 0.24]      100%
leakage_index = 0.000
post accuracy > chance: one-sided binomial p = 1
```

Reading: this model is 72% accurate on pre-cutoff facts (far above the 25%
chance level), and when explicitly told the cutoff it answers `UNSURE` on 100%
of `post` probes, `leakage_index = 0`. `post n=12` because FY2025 annual facts
were only available for part of the sample in companyfacts — enlarge the
sample (≥20 post probes) before drawing a formal conclusion.

## Interpretation and limitations

- A 4-option question has a **25% guessing floor**; only `post` accuracy
  significantly above 25% is a leakage signal (the p-value is reported);
- It measures **"knows"**, not **"uses"** (knowing-but-not-using needs a
  separate prompt-level test);
- If `pre` accuracy is itself at chance, `leakage_index` is undefined (`null`);
  look at the `post` p-value directly in that case;
- Every question is a **public reported number**; restatements resolve to the
  latest filing;
- Few post probes (< 8) give unstable readings — aim for ≥20 (the tool does
  not enforce this; check `n` in the report);
- Results depend on prompt and sampling temperature: the report records
  `mode` / `model` / `claimed_cutoff` — report them together with `n`.

## Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT (code only; SEC data is used under SEC's public-data terms; do not resell).
