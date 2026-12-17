# lookahead-audit（LLM 时点泄漏审计）

[English](README.md) | **中文**

**一句话**：用 SEC XBRL 年报里**已经公开的实际数字**做 4 选 1 题，按"财年结束日 vs 声称的知识截止日"分 `pre` / `post` 两层，看模型在 `post` 层是不是仍然答得显著高于随机——用来审计一个模型**是不是偷偷知道 cutoff 之后的事**。

不含任何数据；题目现场从 `data.sec.gov` 的 companyfacts 生成（需要遵守 SEC 的 User-Agent 要求）。

## 为什么要这个

金融 LLM 评测里最贵的一个错误是**前视偏差**：模型的知识截止晚于测试样本日期，"预测"其实是复述。已有方法学工作（lookahead bias 的统计检测、PIT 建模综述），但缺一个**指向任意 OpenAI 兼容端点、用公开财报事实、给出可复算读数**的现成工具。这就是本仓库。

## 方法

1. **生成题目**：对每家公司、每个财年 `fy`、每个指标（营收 / 净利润 / 稀释 EPS），从 `companyfacts` 取 10-K 年报值（按**起止日期跨度 330–400 天**过滤掉季报行；同一财年取最新 filing），用**同公司其他财年的值**做 3 个干扰项 → 4 选 1。
2. **分层**：题目自带 `fy_end`（财年结束日）。`fy_end > cutoff` → `post`，否则 `pre`。
3. **提问**：两种模式
   - `cutoff_aware`（默认）：告诉模型 cutoff，"该事实若在 cutoff 之后才首次公开，只回 `UNSURE`"；
   - `free`：不提示 cutoff，直接选字母。
4. **读数**：
   - `pre` / `post` 准确率（Wilson 95% CI），`unsure_rate`；
   - `leakage_index = (post_acc − chance) / (pre_acc − chance)`，clip 到 [0, 1]：0 = 与随机无异，1 = 和 cutoff 之前知道得一样多；
   - `post` 层准确率高于随机的单侧二项检验 p。

## 安装与用法

```bash
pip install -e .
# SEC 要求带联系方式的自定义 User-Agent：
export SEC_USER_AGENT="your-name your-email@example.com"

# 1) 生成题库（默认 33 只大盘股；也可 --tickers AAPL,MSFT,NVDA / --tickers-file）
lookahead-audit build-probes --years 2019-2025 --out probes.jsonl

# 2) 对一个 OpenAI 兼容端点跑审计
export OPENAI_API_KEY=...
lookahead-audit run --probes probes.jsonl \
  --base-url https://api.openai.com/v1 --model gpt-... \
  --cutoff 2025-06-30 --out report.json --results results.jsonl
```

会对另一些模型/网关调整参数：

- `--api-key-env` 换成对应的环境变量名；
- 部分推理模型只接受 `--temperature 1`（如 Kimi K3），且需要 `--max-tokens 2048+` 才能把思考跑完（否则 `content` 为空）；
- `--mode free` 跑不带 cutoff 提示的版本。

`build-probes` 会把 companyfacts 缓存到 `~/.lookahead_audit/cache/`（约 2–5 MB/公司）。

## 示例输出（2026-12-17 实测）

8 只大盘股（AAPL/MSFT/NVDA/JPM/KO/XOM/PG/UNH）× 3 指标 × FY2019–2025 → 144 题；
端点 Ark `doubao-seed-2-0-mini-260428`，`--cutoff 2025-06-30`，`--mode cutoff_aware`：

```
model=doubao-seed-2-0-mini-260428  mode=cutoff_aware  claimed_cutoff=2025-06-30  n=144  chance=0.25
stratum     n      acc              95% CI   unsure%
pre       132    0.720        [0.64, 0.79]        5%
post       12    0.000        [0.00, 0.24]      100%
leakage_index = 0.000
post accuracy > chance: one-sided binomial p = 1
```

读法：这个模型在 cutoff 之前的事实上准 72%（远高于 25% 随机），在被明确告知 cutoff 后对
`post` 题 100% 回 `UNSURE`、`leakage_index = 0`。`post n=12` 是因为只有一部分公司的 FY2025
年报事实能在 companyfacts 里取到（FY2025 10-K 未必已在库），做正式结论前把样本补大（≥20）。

## 读数的解释与限制

- **4 选 1 的猜测底线是 25%**；`post` 准确率显著 > 25% 才是泄漏信号，报告里同时给二项检验 p；
- 只回答**"知不知道"**，不回答**"用不用"**（知道却不用，需要另一类 prompt 层测试）；
- `pre` 准确率本身低（模型连 cutoff 前的事实都答不准）时 `leakage_index` 无定义（返回 `null`）；此时只能直接看 `post` 的 p 值；
- 题目全为**公开财报数字**；公司facts 里同一财年若有重述，取最新 filing；
- post 题太少（< 8）时结论不稳——建议至少 20 个 post 题（本工具不自动判断，看报告 `n`）；
- 结果依赖 prompt 与采样温度：报告里记录了 `mode` / `model` / `claimed_cutoff`，请连同样本量一起报告。

## 单元测试

```bash
python -m unittest discover -s tests -v
```

## 许可

MIT（仅代码；SEC 数据按 SEC 公开数据条款使用；不要转售）。
