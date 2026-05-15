# LLM API Integrity Audit SaaS 产品设计文档 v2

> 本版本基于 v1 重写。主要变更：重构方法论（引入分布对比、控制变量、归因分析）、补充 Hidden Test Set 冷启动方案、加入风险类型与检测方法映射表、加入判定决策树、加入 Abuse Prevention、收紧 MVP 范围、明确公开报告与私有报告的法律边界。

---

## 1. 文档目的

本文档定义一个面向开发者、AI 应用团队和 API 平台使用者的 SaaS 服务：用户输入自己的 LLM API Base URL、API Key 和 Model Name 后，系统自动评估该 endpoint 是否存在模型替换、能力降级、上下文缩水、随机 fallback、延迟异常等风险，并输出一份可解释、可分享、可持续监控的可信度审计报告。

本产品的核心立场：

- 不宣称"100% 判断真实模型"。
- 不做法律意义上的"真假鉴定"。
- 通过**多维信号的分布对比**，给出模型真实性相似度、替换风险和质量漂移风险，并明确标注置信度和方法学局限。

---

## 2. 产品定位

### 2.1 一句话定位

**A trust layer for LLM APIs.**

中文定位：**大模型 API 供应商可信度审计平台。**

### 2.2 面向用户的表达

用户输入任意 OpenAI-compatible API endpoint 和 API Key，系统评估该 endpoint 的行为是否与官方声明的模型一致，并检测是否存在替换、降级、上下文缩水和不稳定路由等问题。

### 2.3 推荐英文命名方向

- Model Integrity Audit
- LLM API Authenticity Checker
- Model Substitution Risk Detector
- AI API Trust Monitor
- LLM Endpoint Integrity Check

### 2.4 表达约束（重要）

避免任何带有法律定性的措辞：

- ❌ "We prove the real model."
- ❌ "100% verify your model."
- ❌ "This endpoint is fake / fraud / scam."
- ❌ "Detect fake models with certainty."

使用相对、概率化、可证伪的表达：

- ✅ "We estimate model authenticity and substitution risk."
- ✅ "Endpoint behavior shows significant deviation from the official baseline."
- ✅ "Signals consistent with degraded routing or model substitution."
- ✅ "Statistical similarity to baseline: low (confidence: medium)."

所有用户可见的报告、API 输出、营销文案都必须遵循这套表达约束。详见第 21 节"法律与合规风险"。

---

## 3. 核心问题定义

LLM API 平台、API router、低价中转平台越来越多，开发者和企业用户面临几类核心担忧：

1. **完全替换**：购买的是高级模型，实际收到的是更便宜模型。
2. **静默降级**：平时是真模型，高峰期被替换成便宜模型。
3. **随机混路由**：API 平台随机混用多个模型，用户无法感知。
4. **上下文缩水**：标称长上下文，实际被截断或摘要。
5. **能力阉割**：标称支持 JSON mode / function calling，实际结构化输出不稳定。
6. **来源可疑**：第三方平台价格异常低，用户担心来源、隐私和模型质量。
7. **质量漂移**：模型版本更新或路由调整后悄悄变差。

本产品解决的不是单纯 benchmark，而是 LLM API 的**信任问题**。

---

## 4. 目标用户

### 4.1 个人开发者 / Vibe Coding 重度用户

典型场景：

- 使用 Cursor、Cline、Claude Code、Continue、OpenCode 等工具。
- 每月 API 成本高，想尝试便宜 API 平台。
- 担心便宜平台偷换模型或质量不稳定。
- 希望快速判断某个 endpoint 是否值得接入日常开发流程。

核心诉求：快速、低成本、报告易懂、能判断"能不能用于 coding"。

### 4.2 小团队 CTO / AI 应用负责人

典型场景：

- 团队每月有几百到几千美元模型 API 花费。
- 希望接入更便宜的 API router。
- 需要判断供应商是否稳定、是否会静默降级。
- 需要对比官方 API、OpenRouter-like 平台、便宜中转平台。

核心诉求：可信报告、持续监控、报警、SLA 风险评估。

### 4.3 API 平台 / Router 平台（B2B）

典型场景：

- 正规 API 平台希望证明自己没有偷换模型。
- 希望在官网展示第三方检测 badge。
- 希望用透明度建立信任。

核心诉求：Trust badge、定期审计报告、公开页面、行业背书。

### 4.4 用户优先级

第一阶段优先服务 4.1（个人开发者），通过免费 Quick Check 获得流量和口碑，再向 4.2 转化为付费用户。4.3 是长期 B2B 方向，需要在产品口碑建立之后再启动。

---

## 5. 产品目标与非目标

### 5.1 第一阶段目标

1. 支持 OpenAI-compatible endpoint 一次性检测。
2. 提供 Quick Check / Standard Audit / Deep Audit 三档。
3. 对比官方 baseline 的**分布**而非单次输出，输出 Model Integrity Score。
4. 检测：能力差异、长上下文差异、JSON 输出稳定性、延迟异常、随机降级迹象。
5. 生成可分享的报告页面。
6. 建立基础 hidden test set（45–60 个用例）。

### 5.2 第二阶段目标

1. 持续监控（定时跑、drift chart）。
2. Provider trust leaderboard（带申诉机制）。
3. 报警（Email / Slack / webhook）。
4. 团队协作和历史报告留存。
5. 支持更多 provider：Anthropic、Gemini、Azure OpenAI、Bedrock。

### 5.3 非目标

第一阶段不做：

1. 100% 证明模型真实身份。
2. 对所有闭源模型做法律意义上的鉴定。
3. 替代完整的企业 AI 安全审计。
4. 对第三方平台做带有法律定性的"真假模型"判决。
5. 大规模公开点名攻击具体 API 平台。

---

## 6. 用户使用流程

### 6.1 一次性检测流程

1. 用户进入检测页面。
2. 输入 API Base URL、API Key、Model Name。
3. 选择测试模式：Quick / Standard / Deep。
4. 设置成本预算（默认 $1 / $5 / $20）。
5. 系统估算请求数量、预计 token 消耗、预计完成时间。
6. 用户确认 ToS（包括"我有权使用此 Key"声明）。
7. 后台异步执行 audit job。
8. 实时展示进度。
9. 生成报告。
10. 用户可查看、下载、分享（默认私有）。

### 6.2 持续监控流程

1. 用户保存 endpoint 配置。
2. 选择监控频率：每天 / 每周 / 每小时。
3. 选择检测强度。
4. 设置异常阈值（例如 Integrity Score 下降超过 10 分触发报警）。
5. 系统定期运行测试。
6. 检测到质量下降、延迟异常、疑似 fallback 时发送通知。

### 6.3 默认隐私行为

- 一次性检测的 API Key 在 job 完成后**立即销毁**。
- 报告默认**私有**，需用户显式生成 share link 才能分享。
- 公开报告（带 provider 名称）走单独流程，详见第 21 节。

---

## 7. 测试模式设计

| 模式 | 请求量 | 预计耗时 | 输出可信度 | 适合用户 | 成本预算建议 |
|---|---:|---:|---|---|---:|
| Quick Check | 30–60 次 | 2–5 分钟 | 低到中 | 个人开发者 | < $1 |
| Standard Audit | 150–400 次 | 10–20 分钟 | 中到高 | 小团队 / CTO | $3–$8 |
| Deep Audit | 800–2000 次 | 30–60 分钟 | 高 | 企业 / API 平台 | $15–$40 |
| Continuous Monitor | 每次 20–50 次，按频率累积 | 后台 | 随时间提高 | 企业 / 重度用户 | 按订阅 |

**Quick Check 输出明确标注 "Low confidence — use Standard Audit for actionable judgment"**，防止用户基于不充分样本做决策。

---

## 8. 风险类型与检测方法映射

"掺水"不是单一行为，而是一组风险。每类风险有不同的检测难度、所需样本量和合适的方法。

### 8.1 风险类型

| 编号 | 风险类型 | 描述 | 检测难度 | 所需样本量 | 主要检测信号 |
|---|---|---|---|---:|---|
| R1 | 完全模型替换 | 标称大模型，实际是小模型 | 中 | 30+ | 能力分布显著低于 baseline |
| R2 | 量化版本替换 | 部署量化或低精度版本 | 高 | 100+ | 复杂任务和长上下文表现下降 |
| R3 | 随机模型替换 | 部分请求走真模型，部分走廉价模型 | 高 | 200+ | 输出质量呈多峰分布,方差异常 |
| R4 | 高峰期降级 | 高负载时 fallback 到便宜模型 | 极高 | 持续监控 | 时间序列上质量分段下降 |
| R5 | 上下文长度缩水 | 标称 128K,实际超出后截断或忽略 | 中 | 5–20 | NIAH(needle-in-a-haystack)失败 |
| R6 | 工具调用能力缩水 | function calling / JSON mode 不稳定 | 中 | 30+ | schema 错误、enum 错误、字段缺失 |
| R7 | API 元数据异常 | usage/finish_reason/model 字段不一致 | 低 | 10+ | 字段缺失、token 数学不闭合 |
| R8 | 系统提示注入 | 平台偷偷加 system prompt 影响输出 | 中 | 30+ | 输出有平台特征痕迹、风格突变 |
| R9 | 缓存或重放 | 平台缓存常见请求,小变体也返回相同 | 中 | 20+ | 相同 prompt 多次请求 TTFT 异常一致 |

### 8.2 风险 × 方法映射表

每种风险用什么方法检测、需要多少样本、置信度上限是多少:

| 风险 | Capability Eval | Behavior Fingerprint | NIAH | JSON/Tool Test | Latency Fingerprint | Consistency (Repeat) | Metadata Check | 时间序列 |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| R1 完全替换 | ●●● | ●● | ○ | ○ | ○ | ● | ○ | ○ |
| R2 量化 | ●●● | ●● | ●● | ● | ● | ● | ○ | ○ |
| R3 随机替换 | ●● | ●● | ○ | ○ | ●● | ●●● | ○ | ● |
| R4 高峰期降级 | ● | ● | ○ | ○ | ●● | ●● | ○ | ●●● |
| R5 上下文缩水 | ○ | ○ | ●●● | ○ | ○ | ● | ● | ○ |
| R6 工具能力缩水 | ○ | ● | ○ | ●●● | ○ | ●● | ● | ○ |
| R7 元数据异常 | ○ | ○ | ○ | ○ | ○ | ○ | ●●● | ○ |
| R8 系统提示注入 | ● | ●●● | ○ | ○ | ○ | ● | ○ | ○ |
| R9 缓存重放 | ○ | ● | ○ | ○ | ●●● | ●● | ●● | ○ |

(●●● 主要信号,●● 辅助信号,● 弱信号,○ 不适用)

### 8.3 检测能力边界

诚实标注我们能做和不能做的:

**能可靠检测**:
- R1 完全替换(模型差距大时)
- R5 上下文缩水
- R6 工具能力缩水
- R7 元数据异常

**部分可检测**:
- R2 量化(需要足够难的题来区分)
- R3 随机替换(需要大量样本和方差分析)
- R8 系统提示注入(需要专门的探针题)

**只能通过持续监控发现**:
- R4 高峰期降级
- 跨时间的质量漂移

**几乎无法检测**:
- 提供方使用真模型但加了非常隐蔽的后处理。
- 提供方用一个能力非常接近的同代模型替换(如 GPT-4o 替换为 GPT-4o-mini 处理简单任务)。

这些边界必须在报告和方法学说明中明确披露。

---

## 9. 检测方法论(核心重写)

v1 的关键缺陷是把"对比 baseline"当作单次输出对比。LLM 输出是非确定性的,同一个官方模型两次跑结果都会不一样。本节重写为**分布对比 + 控制变量 + 归因分析**三层。

### 9.1 第一原则:分布对比,不是单点对比

#### 9.1.1 问题

对单个 prompt,官方模型的输出本身就是一个分布(受 temperature、采样、模型内部随机性影响)。两个不同模型的输出分布可能重叠,单次结果"接近 baseline"或"偏离 baseline"都不构成证据。

#### 9.1.2 解决思路

- 对每个测试题,官方 baseline 也跑 **N 次**(N >= 5,Deep Audit N >= 20)。
- 对用户 endpoint 也跑 N 次(在预算允许范围内)。
- 比较的是**评分分布**,不是单次评分。

#### 9.1.3 统计检验

使用以下方法判断分布差异:

- **Mann-Whitney U test**:对每个测试题,判断 endpoint 的得分分布是否显著低于 baseline 分布。
- **Kolmogorov-Smirnov test**:判断两个分布是否来自同一总体。
- **Bimodality coefficient**:用于检测 R3(随机替换)的多峰分布特征。
- **CUSUM / Change point detection**:用于持续监控,检测 R4(时间序列上的降级)。

报告中只展示直观指标(如"endpoint 评分中位数比 baseline 低 18 分"),统计检验作为内部决策依据。

### 9.2 第二原则:控制变量

"endpoint 能力下降" != "模型被替换"。可能的混淆因素:

| 混淆因素 | 影响 | 控制方法 |
|---|---|---|
| 平台注入 system prompt | 影响输出风格和能力 | 同一题用空 system prompt 和默认 system prompt 各跑一组 |
| temperature 默认值不同 | 影响输出多样性 | 显式传入 temperature=0 和 temperature=0.7 各跑一组 |
| max_tokens 限制 | 影响长输出题表现 | 显式设置 max_tokens,检查 finish_reason |
| 平台 safety filter | 触发拒答 | 设置非敏感测试集和敏感探针测试集对比 |
| 区域和网络延迟 | 影响 latency 指纹 | 多个区域跑,只用相对差异 |
| 模型版本快照 | 官方模型本身在更新 | baseline 标注采集日期和模型版本字符串 |

实施上,每个测试题的**调用参数都固定**(temperature、top_p、max_tokens、seed 如果支持),并记录到 `params_hash`。baseline 和 endpoint 必须用相同的 `params_hash` 对比。

### 9.3 第三原则:归因分析

得到"endpoint 偏离 baseline"的结论后,需要进一步推断**最可能的原因**。这是产品价值核心,因为用户最关心"那这是被换了吗"。

归因决策树(简化版):

```text
观察到偏离 baseline
├── 偏离主要集中在某一类任务(如 coding)
│   ├── 简单任务正常,复杂任务变差 → 可能是 R2 量化
│   └── 全面变差 → 可能是 R1 完全替换
├── 偏离呈现高方差/多峰
│   └── 怀疑 R3 随机替换
├── 偏离与时间相关
│   └── 怀疑 R4 高峰期降级(需持续监控确认)
├── 长上下文专项失败,短上下文正常
│   └── R5 上下文缩水
├── JSON/工具调用失败率高,其他正常
│   └── R6 工具能力缩水
├── usage/finish_reason 字段异常
│   └── R7 元数据问题(可能是平台 bug,也可能是替换)
├── 输出风格突变,有平台特征
│   └── 怀疑 R8 系统提示注入
└── TTFT 和 inter-token 异常一致
    └── 怀疑 R9 缓存或代理
```

每个归因结论必须附带:

- 支持该结论的具体证据(哪几个题、什么分数差距)。
- 该结论的置信度。
- 其他可能的解释。

### 9.4 测试组成

#### 9.4.1 公开 Benchmark(基础参考)

- HumanEval / MBPP(代码,部分题)
- MMLU(知识,采样使用)
- GSM8K(数学推理)
- LongBench(长上下文)

**公开 benchmark 仅用于建立粗略能力地图,不用于最终评分**,因为存在 benchmark gaming 风险。

#### 9.4.2 Hidden Test Set(产品核心)

自研隐藏题集,分类:

1. Coding(代码修复、多文件、bug 复现)— 15 题
2. Reasoning(推理陷阱、多步逻辑)— 8 题
3. Long Context(NIAH、多 needle、文档问答)— 6 题
4. JSON / Function Calling(复杂 schema、enum、嵌套)— 7 题
5. Instruction Following(精确格式、约束)— 5 题
6. Refusal Style(拒答风格探针)— 4 题
7. System Prompt 探针(检测平台注入)— 3 题
8. Metadata / Latency(全部用例自动记录)

总计 48 题(MVP),Standard Audit 多倍重复运行。

#### 9.4.3 Hidden Test Set 冷启动方案

这是 MVP 的关键阻塞项,设计如下:

**Week 1 — 起点**:

- 从公开 benchmark 中**改编** 20 题(改变量、改场景、改顺序),不直接用原题以降低 benchmark gaming 风险。
- 从真实开发场景(GitHub issue、Stack Overflow)中编写 15 题。
- 写 13 题专项(NIAH、JSON、metadata)。

**Week 2 — 验证区分度**:

- 用 5 个已知不同等级的模型跑(如 GPT-4o、GPT-4o-mini、GPT-3.5、Claude Sonnet、Claude Haiku)。
- 保留**区分度大**(top 模型和差模型在该题上得分差 >= 30 分)的题。
- 区分度小或所有模型都满分/都失败的题剔除。

**Week 4 后 — 持续扩充**:

- 每月增加 10–20 题。
- 监控题目的"被泄漏"信号:如果某题在多个 provider 上突然全员满分,可能被加入对方训练集,需要替换。
- 一部分题(20%)保持完全隐藏,只用于内部交叉验证。

### 9.5 行为指纹

提取模型输出的统计特征:

- 回答长度分布
- Markdown 使用频率(headers、bold、code block 比例)
- 代码注释风格(行注释 vs 块注释、注释密度)
- 拒答模板(短语、句式)
- 常用过渡词("certainly"、"of course"、"sure")
- 是否先解释再回答 vs 先答后解释
- caveat 频率("however"、"keep in mind")
- 多轮对话中的上下文保持模式

**行为指纹的定位是辅助信号,不能单独证明替换**。原因:同一系列模型(如 Claude Sonnet 3.5 和 3.7)的行为指纹高度接近;不同 prompt 模板会大幅改变行为。

具体用法:计算 endpoint 行为向量与 baseline 行为向量的余弦距离,只在**距离超过同模型自我距离 95 分位数**时才作为偏离证据。

### 9.6 Logprobs 指纹(降级为可选)

⚠️ **v1 高估了这一信号**。现实约束:

- OpenAI 的 top-5 logprobs 来自 sampling 后,有 watermark 干扰,无法直接用于身份识别。
- Anthropic 不开放 logprobs。
- 大量第三方 OpenAI-compatible 平台不返回 logprobs。
- 即使可获取,不同平台格式不统一。

因此 logprobs 仅用于:

- 检测**同一 endpoint 内部**的多次请求是否高度一致(R9 缓存信号)。
- 当 endpoint 和官方都支持 logprobs 时,作为附加的高置信度信号。

不作为主要评分维度。

### 9.7 Streaming / Latency 指纹(定位重新校准)

⚠️ v1 把 streaming 节奏当成"指纹"。现实约束:

- 任何代理层(Cloudflare、API gateway、自建反代)都会破坏 inter-token timing。
- batching / continuous batching 会显著改变 TTFT。
- 网络区域、用户带宽都影响测量。

因此重新定位:

- TTFT、tokens/sec、latency variance **仅用于性能特征对比**,不用于身份识别。
- 主要价值:
  - 异常一致的 TTFT(可能是缓存)。
  - 异常巨大的 latency variance(可能是 fallback 触发)。
  - 高负载时段的性能塌陷(R4 的关键信号)。

报告中明确标注"latency 信号仅供参考,受网络和代理影响"。

---

## 10. 评分体系

### 10.1 评分流程

```text
原始测试结果(每题 N 次)
↓
单题统计(均值、方差、分布对比)
↓
维度得分(7 个维度,0–100)
↓
加权汇总 → Model Integrity Score(0–100)
↓
归因分析 → Risk Type + Risk Level
↓
置信度评估 → Confidence(Low / Medium / High)
↓
最终判定(决策树,见 10.4)
```

### 10.2 维度权重

| 维度 | 权重 | 说明 |
|---|---:|---|
| Capability Match | 30% | 能力分布与官方 baseline 的接近程度 |
| Behavioral Match | 15% | 输出行为指纹接近程度 |
| Long Context Match | 15% | 长上下文能力(NIAH 等)是否一致 |
| Tool / JSON Fidelity | 10% | 工具调用和结构化输出稳定性 |
| Consistency Across Runs | 15% | 多次运行的分布是否合理(检测 R3) |
| Latency Profile | 10% | 性能特征是否异常(仅辅助) |
| API Metadata Integrity | 5% | usage、finish_reason、model 字段一致性 |

权重调整说明(相对 v1):

- Behavioral Match 从 20% → 15%(行为指纹可靠性有限)。
- Consistency Across Runs 从 10% → 15%(这是检测随机替换的关键)。
- Latency Fingerprint 改名为 Latency Profile,从 10% 保留但用途收窄。

### 10.3 分数到风险等级

| 分数 | 风险等级 | 含义 |
|---:|---|---|
| 85–100 | Low Risk | 行为分布与官方 baseline 高度接近 |
| 70–84 | Moderate Risk | 存在可测量偏差,需关注 |
| 50–69 | High Risk | 多维度显著偏离 baseline |
| 0–49 | Critical Risk | 能力、行为或元数据严重异常 |

**严格规则**:Low Confidence 时不输出 Low Risk 或 Critical Risk。最高只能是"Moderate Risk (Low Confidence)",最低只能是"High Risk (Low Confidence) — run a Standard Audit to confirm"。这是为了避免基于小样本误导用户。

### 10.4 判定决策树

最终风险判定不仅看分数,还看证据组合:

```text
Integrity Score < 50
└─ 至少 2 个独立信号支持偏离 → Critical Risk
└─ 仅 1 个信号(可能是测试偶然)→ High Risk + 建议 Deep Audit

Integrity Score 50–69
└─ 偏离集中在某一类任务 → High Risk + 归因到具体风险类型
└─ 偏离分散 → High Risk + 标注"原因不明,建议 Deep Audit"

Integrity Score 70–84
└─ 没有发现明显异常模式 → Moderate Risk(普通偏差)
└─ 发现多峰分布 → Moderate Risk + R3 怀疑标记

Integrity Score 85+
└─ 无异常 → Low Risk
└─ Latency 异常但能力正常 → Low Risk + 性能备注
```

### 10.5 Confidence 计算

Confidence 由以下因子决定:

| 因子 | 影响 |
|---|---|
| 样本量(请求数) | 越多越高 |
| 覆盖维度数 | 覆盖维度越全越高 |
| 重复次数 | N >= 5 才能开始评估分布,N >= 20 才能高置信 |
| 关键 metadata 可获取性 | usage、finish_reason 缺失会降低 |
| logprobs 可获取性 | 可获取会提升 |
| 官方 baseline 新鲜度 | baseline 太旧会降低 |

简化规则:

- Quick Check → 默认 Low Confidence。
- Standard Audit → 默认 Medium Confidence,无关键 metadata 时降至 Low。
- Deep Audit → 默认 High Confidence,样本不达标时降级。

### 10.6 报告示例

```text
Endpoint:        https://api.example-router.com/v1
Claimed Model:   claude-sonnet-4-5
Audit Mode:      Standard Audit
Requests Used:   312
Estimated Cost:  $4.18
Test Duration:   14 min 32 sec
Baseline:        official Claude Sonnet 4.5, collected 2026-05-10

Model Integrity Score: 64 / 100
Risk Level:            High Risk
Confidence:            Medium

Top signals:
  • Capability Match:        58/100  (coding tasks: median 22 pts below baseline)
  • Long Context Match:      41/100  (NIAH 32K+ failure rate 4x baseline)
  • Consistency Across Runs: 52/100  (bimodal score distribution on 6 tasks)
  • Latency Profile:         normal

Suspected pattern: R3 (Random Substitution)
  Evidence: Bimodal distribution on coding tasks with two clusters
  (cluster A consistent with claimed model, cluster B ~15 pts lower).
  Approximately 30% of requests appear to be routed to a weaker model.

Alternative explanations:
  • Platform may inject system prompt that degrades coding behavior.
  • Some tasks may have triggered safety filter.

Recommended action:
  Do not use this endpoint for production coding workflows without
  a Deep Audit. Acceptable for non-critical text generation if cost
  savings are significant.
```

---

## 11. 报告设计

### 11.1 报告首页

- Claimed Model
- Endpoint(脱敏显示,如 `api.****.com/v1`)
- Audit Mode
- Overall Risk Level
- Model Integrity Score
- Confidence(突出显示)
- Requests Used / Estimated Cost / Test Duration
- Baseline Version 和采集时间
- 报告生成时间

### 11.2 分项结果

每个维度的得分、与 baseline 的差距、是否触发异常标记。可展开查看具体测试题表现。

### 11.3 风险解释(Why this score)

每份报告必须包含**自然语言的归因解释**,说明:

- 主要异常出现在哪些维度。
- 最可能的风险类型(R1–R9)。
- 支持该结论的具体证据。
- 替代解释。
- 建议下一步。

### 11.4 代表性案例对比

展示 3–5 个最有代表性的测试用例,**显示 baseline 输出和 endpoint 输出的并排对比**(脱敏后)。这是用户最容易看懂的部分。

### 11.5 方法学说明(Methodology)

每份报告底部必须包含方法学小节,说明:

- 用了多少题、跑了多少次。
- 评分如何计算。
- 哪些信号是主要的、哪些是辅助的。
- 已知的方法学局限。

### 11.6 分享与导出

- 默认私有,带 token 的 share link。
- 公开 share 需要额外确认(详见 21.2)。
- PDF / JSON / Markdown 导出。
- Team workspace 留存(付费功能)。

### 11.7 用户禁止行为

报告页面用户协议中明确:

- 不得篡改报告内容后分享。
- 公开传播报告时必须保留方法学说明和置信度标注。
- 不得用本报告作为对供应商的法律或公开指控依据。

---

## 12. 系统架构

### 12.1 总体架构

```text
Frontend
  ├── Landing & Marketing
  ├── Audit Form
  ├── Job Status Page
  ├── Report Page
  ├── Share Page (public, sanitized)
  └── Dashboard

Backend API (Django + DRF)
  ├── Auth & Billing
  ├── Provider Adapter Layer
  ├── Key Vault (KMS-backed)
  ├── Audit Job Scheduler
  ├── Evaluation Runner
  ├── Baseline Store
  ├── Scoring Engine
  ├── Attribution Engine          ← 新增
  ├── Report Generator
  ├── Notification Service
  └── Abuse Detection Service     ← 新增

Worker Layer (Celery)
  ├── Prompt Runner
  ├── Benchmark Runner
  ├── Latency Recorder
  ├── Streaming Recorder
  ├── Judge Runner (LLM-as-judge)
  ├── Baseline Refresher          ← 新增,定期刷新 baseline
  └── Report Builder

Storage
  ├── PostgreSQL (主数据)
  ├── Redis (队列 + 缓存)
  ├── Object Storage (报告 PDF、原始 response)
  └── KMS / Secrets Manager (API Key 加密)
```

### 12.2 推荐技术栈

- Backend:Django + Django REST Framework
- Async:Celery + Redis
- DB:PostgreSQL
- Frontend:第一版 Django Templates + HTMX/Alpine.js 即可;之后再 Next.js
- 报告:HTML + WeasyPrint(PDF)
- Secrets:AWS KMS 或 GCP KMS
- Object Storage:S3-compatible
- Eval Runner:Python service
- 部署:Docker + Nginx + Gunicorn

第一版直接 Django + Celery + PostgreSQL,不引入额外架构复杂度。

---

## 13. 核心模块设计

### 13.1 Provider Adapter Layer

负责统一不同 provider 的调用格式。

第一版优先:

- OpenAI-compatible `/v1/chat/completions`(流式 + 非流式)

第二版:

- OpenAI-compatible `/v1/responses`
- Anthropic native API
- Gemini native API
- Azure OpenAI
- Bedrock
- Ollama / 本地 endpoint

Adapter 统一输出结构:

```json
{
  "response_text": "...",
  "model_returned": "...",
  "usage": {
    "prompt_tokens": 123,
    "completion_tokens": 456,
    "total_tokens": 579
  },
  "finish_reason": "stop",
  "ttft_ms": 800,
  "tokens_per_second": 42.3,
  "inter_token_times_ms": [12, 14, 18, ...],
  "streaming_events": [],
  "logprobs_available": false,
  "raw_response": {}
}
```

### 13.2 Key Vault

API Key 是产品信任核心。

要求:

1. API Key 落库前用 KMS 加密。
2. 一次性 audit 模式下,job 完成后立即销毁 Key,不留备份。
3. Worker 只在 job 执行期间从 KMS 解密到内存,不写盘、不入日志。
4. 不对用户 prompt / response 做训练用途。
5. 对用户透明:展示本次测试会发送哪些 prompt 类别(具体题目可保密)。
6. 用户可设置 token / cost 预算硬上限。
7. 提供"立即删除我的 Key"按钮(对已保存的 endpoint)。

前端文案:

```text
Your API key is encrypted at rest using KMS and only decrypted in
memory during the audit. We do not log keys, prompts, or responses
in a way that allows reconstruction. For one-time audits, your key
is destroyed immediately after the job completes.
```

### 13.3 Audit Job Scheduler

Job 状态机:

```text
pending → estimating → awaiting_user_confirmation
       → running → scoring → completed
                          → failed
       → cancelled
```

新增 `awaiting_user_confirmation` 状态:在估算完成后,展示预计请求数和成本,用户必须显式确认才继续。这是预算保护的关键。

核心字段见第 14 节数据模型。

### 13.4 Evaluation Runner

执行流程:

```text
Load test suite (固定 params_hash)
↓
Load matching baseline runs (相同 params_hash, N 次)
↓
对每个测试题,并发调用 target endpoint N 次
↓
记录 response、metadata、latency
↓
Assertion 执行(JSON schema、关键字、长度等)
↓
LLM-as-judge 评分(对开放题)
↓
Feature Extraction(行为指纹)
↓
统计检验 vs baseline 分布
↓
Scoring Engine 计算维度分
↓
Attribution Engine 推断风险类型
↓
Report Builder 生成报告
```

### 13.5 Baseline Store

官方 baseline 必须定期刷新并记录版本:

```text
official_model_baseline
  id
  official_provider           — e.g. "openai", "anthropic"
  model_id                    — e.g. "gpt-4o-2024-11-20"
  model_version_label         — 人类可读版本
  baseline_snapshot_id        ← 新增,标识一次完整 baseline 采集
  test_case_id
  params_hash                 — 调用参数的 hash,确保对比公平
  run_index                   ← 新增,同题 N 次
  response_text
  response_embedding
  behavior_features (JSON)    ← 新增,提取的行为特征向量
  usage
  ttft_ms
  tokens_per_second
  finish_reason
  score
  created_at
```

Baseline 刷新策略:

- 主流模型每周刷新一次。
- 模型版本变更(如 OpenAI 推出新 snapshot)立即触发刷新。
- 旧 baseline 保留 6 个月,用于历史报告复现。

### 13.6 Scoring Engine

输入:

- 用户 endpoint 的 N 次输出
- 匹配的官方 baseline N 次输出
- 测试用例评分
- latency 数据
- metadata 数据

输出:

- 7 个维度得分
- Model Integrity Score
- 触发的异常标记列表

### 13.7 Attribution Engine(新增)

输入:维度得分 + 异常标记。
输出:最可能的风险类型(R1–R9)+ 证据 + 替代解释。

实现方式:规则引擎(if-else 决策树),第二版可考虑加入轻量 ML 分类器(用历史 audit 数据训练)。

### 13.8 Abuse Detection Service(新增)

详见第 22 节。

---

## 14. 数据模型

相对 v1 新增了 BaselineSnapshot、AuditFinding、ProviderQualityHistory、AbuseSignal 四张表。

### 14.1 UserEndpoint

```python
class UserEndpoint(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    name = models.CharField(max_length=128)
    base_url = models.URLField()
    api_format = models.CharField(max_length=32)  # openai, anthropic, gemini, ...
    encrypted_api_key = models.TextField(null=True, blank=True)
    key_kms_key_id = models.CharField(max_length=128, null=True, blank=True)
    one_time_only = models.BooleanField(default=True)
    key_destroyed_at = models.DateTimeField(null=True, blank=True)
    is_public_endpoint = models.BooleanField(default=False)  # 用户标注此 endpoint 是否是公开服务
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
```

### 14.2 AuditJob

```python
class AuditJob(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    endpoint = models.ForeignKey(UserEndpoint, on_delete=models.SET_NULL, null=True)
    claimed_model = models.CharField(max_length=128)
    audit_mode = models.CharField(max_length=32)  # quick, standard, deep, monitor
    status = models.CharField(max_length=32)

    # 预算控制
    request_budget = models.IntegerField(null=True, blank=True)
    token_budget = models.IntegerField(null=True, blank=True)
    cost_budget_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    estimated_cost_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True)
    actual_cost_usd = models.DecimalField(max_digits=10, decimal_places=4, null=True)

    # 进度
    total_tests = models.IntegerField(default=0)
    completed_tests = models.IntegerField(default=0)
    failed_tests = models.IntegerField(default=0)

    # 结果
    final_score = models.FloatField(null=True, blank=True)
    confidence = models.CharField(max_length=32, null=True, blank=True)
    risk_level = models.CharField(max_length=32, null=True, blank=True)
    suspected_risk_type = models.CharField(max_length=16, null=True, blank=True)  # R1..R9

    # baseline 引用
    baseline_snapshot = models.ForeignKey(
        'BaselineSnapshot', on_delete=models.SET_NULL, null=True
    )

    # 时间
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    error_message = models.TextField(null=True, blank=True)
```

### 14.3 TestCase

```python
class TestCase(models.Model):
    name = models.CharField(max_length=128)
    category = models.CharField(max_length=64)
    # coding, reasoning, json, long_context, instruction, refusal,
    # system_prompt_probe, metadata
    prompt_template = models.TextField()
    expected_behavior = models.TextField(null=True, blank=True)
    assertion_config = models.JSONField(default=dict)
    judge_config = models.JSONField(default=dict)  # LLM-as-judge 配置
    difficulty = models.IntegerField(default=1)
    discrimination_score = models.FloatField(null=True, blank=True)
    # ↑ 区分度:基于历史结果计算的有效性指标
    is_hidden = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    suspected_leaked = models.BooleanField(default=False)
    # ↑ 是否怀疑被泄漏(全员满分)
    created_at = models.DateTimeField(auto_now_add=True)
```

### 14.4 AuditResult

```python
class AuditResult(models.Model):
    job = models.ForeignKey(AuditJob, on_delete=models.CASCADE)
    test_case = models.ForeignKey(TestCase, on_delete=models.CASCADE)
    run_index = models.IntegerField(default=0)  # 同题第 N 次

    prompt_rendered = models.TextField()
    params_hash = models.CharField(max_length=128)

    response_text = models.TextField(null=True, blank=True)
    raw_response = models.JSONField(default=dict)
    usage = models.JSONField(default=dict)
    ttft_ms = models.IntegerField(null=True, blank=True)
    tokens_per_second = models.FloatField(null=True, blank=True)
    inter_token_times = models.JSONField(default=list)
    finish_reason = models.CharField(max_length=64, null=True, blank=True)
    model_returned = models.CharField(max_length=128, null=True, blank=True)

    assertion_score = models.FloatField(null=True, blank=True)
    judge_score = models.FloatField(null=True, blank=True)
    behavior_features = models.JSONField(default=dict)

    error_message = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
```

### 14.5 BaselineSnapshot(新增)

```python
class BaselineSnapshot(models.Model):
    """一次完整的官方 baseline 采集快照,对应一组完整测试。
    报告必须引用具体的 snapshot,保证可复现。"""
    official_provider = models.CharField(max_length=64)
    model_id = models.CharField(max_length=128)
    model_version_label = models.CharField(max_length=128)
    test_set_version = models.CharField(max_length=64)
    runs_per_case = models.IntegerField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
```

### 14.6 BaselineResult

```python
class BaselineResult(models.Model):
    snapshot = models.ForeignKey(BaselineSnapshot, on_delete=models.CASCADE)
    test_case = models.ForeignKey(TestCase, on_delete=models.CASCADE)
    run_index = models.IntegerField()
    params_hash = models.CharField(max_length=128)
    response_text = models.TextField()
    raw_response = models.JSONField(default=dict)
    usage = models.JSONField(default=dict)
    ttft_ms = models.IntegerField(null=True, blank=True)
    tokens_per_second = models.FloatField(null=True, blank=True)
    behavior_features = models.JSONField(default=dict)
    score = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
```

### 14.7 AuditFinding(新增)

存储单条异常发现,用于报告组装和审计追溯。

```python
class AuditFinding(models.Model):
    job = models.ForeignKey(AuditJob, on_delete=models.CASCADE)
    finding_type = models.CharField(max_length=64)
    # capability_drop, bimodal_distribution, long_context_failure,
    # json_schema_error, metadata_mismatch, cache_pattern, ...
    severity = models.CharField(max_length=16)  # info, warning, critical
    risk_type_hint = models.CharField(max_length=16, null=True, blank=True)  # R1..R9
    description = models.TextField()
    evidence = models.JSONField(default=dict)
    # ↑ 包含触发该 finding 的具体测试题、分数、统计量
    confidence = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
```

### 14.8 ProviderQualityHistory(新增)

存储持续监控的时间序列数据,长期看是产品最值钱的资产。

```python
class ProviderQualityHistory(models.Model):
    endpoint = models.ForeignKey(UserEndpoint, on_delete=models.CASCADE)
    job = models.ForeignKey(AuditJob, on_delete=models.SET_NULL, null=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    integrity_score = models.FloatField()
    capability_score = models.FloatField()
    behavior_score = models.FloatField()
    long_context_score = models.FloatField()
    json_score = models.FloatField()
    consistency_score = models.FloatField()
    latency_p50 = models.FloatField(null=True, blank=True)
    latency_p95 = models.FloatField(null=True, blank=True)
    audit_mode = models.CharField(max_length=32)

    class Meta:
        indexes = [
            models.Index(fields=['endpoint', 'timestamp']),
        ]
```

### 14.9 AbuseSignal(新增)

```python
class AbuseSignal(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, null=True)
    ip_address = models.GenericIPAddressField(null=True)
    signal_type = models.CharField(max_length=64)
    # rapid_endpoint_rotation, unusual_key_pattern,
    # known_provider_key_leak_report, excessive_audit_volume, ...
    severity = models.CharField(max_length=16)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
```

---

## 15. Promptfoo 与外部工具的使用

### 15.1 定位

Promptfoo、Inspect AI、lm-evaluation-harness 等都是**底层执行工具**,不是最终产品。

本产品自己负责:

- 用户管理、计费、Key 安全。
- baseline 数据库和版本管理。
- hidden test set。
- 评分体系和归因引擎。
- 报告生成、分享、PDF。
- 持续监控和报警。
- 法律合规边界。

外部工具可负责:

- 批量执行 prompt(可选)。
- LLM-as-judge(可借用现成实现)。
- 公开 benchmark 的标准化运行。

### 15.2 集成策略

**第一阶段**:**不**集成 Promptfoo,自研轻量 Runner。原因:

- Promptfoo 的 provider 抽象不完全契合"OpenAI-compatible 任意 endpoint"场景。
- 自研 Runner 才能精细控制 params_hash、并发、N 次重复等关键逻辑。
- 减少外部依赖,降低 MVP 风险。

**第二阶段**:作为**可选**执行引擎引入,主要用于:

- 公开 benchmark 的回归测试。
- 给企业用户提供"用你自己的 Promptfoo config 跑一遍"的高级功能。

### 15.3 LLM-as-judge

开放题(coding、reasoning)需要 LLM 评判。

实现要求:

- Judge 模型必须**比被测模型更强**或为不同系列(避免同模型自评偏好)。
- 第一版用 GPT-5 / Claude Opus 4.7 / Gemini 3 之一作为 judge,在系统中配置。
- 每个判题 prompt 给出 rubric 和打分区间(0–10)。
- 同一题用 2 个不同 judge 跑,取均值,差距过大时标记为"judge 不稳定"。
- Judge 成本计入运营成本,不计入用户预算。

---

## 16. MVP 范围(收紧版)

v1 的 MVP 范围过宽,新版本拆成三个发布节奏。

### 16.1 Week 1–2:Internal Alpha(只给自己和少数测试者)

目标:打通从输入到报告的最小闭环。

- 用户输入 endpoint + key + model name(无注册,session-only)。
- OpenAI-compatible adapter(仅 chat/completions,流式)。
- 20 个测试题(Coding 8 + JSON 5 + NIAH 3 + Metadata 4)。
- Baseline 手工采集(用 GPT-4o-mini、Claude Haiku、GPT-4o、Claude Sonnet)。
- 简单评分(只算 Capability Match + Metadata Integrity 两个维度)。
- HTML 报告,无 PDF、无分享链接。
- 单机 Django + Celery + SQLite。
- 关键目标:**验证我们能否区分 GPT-4o-mini 和 Claude Sonnet** 这种明显差异。

### 16.2 Week 3–6:Public MVP(免费工具)

- 用户注册(email magic link 即可)。
- 完整 OpenAI-compatible 适配。
- 48 个测试题(完整 MVP 测试集)。
- Quick Check + Standard Audit(Deep Audit 暂不开放)。
- 7 个维度的完整评分。
- 归因引擎(规则版本)。
- 报告页 + 分享链接(默认私有)。
- API Key 加密(KMS)+ one-time 自动销毁。
- 成本预算硬上限。
- Landing page + FAQ + Methodology 页面。
- 基础 Abuse Detection(rate limit、IP 检测)。
- 切 PostgreSQL,部署到容器。

### 16.3 Week 7–12:付费 Standard / Deep

- Stripe 接入。
- Deep Audit 开放。
- PDF 报告 + Markdown / JSON 导出。
- 历史报告留存。
- 简单的 endpoint 保存功能。
- Email 通知。

### 16.4 Week 12 之后:持续监控和团队

- 定时监控 + drift chart。
- 团队 workspace。
- Slack / webhook 通知。
- Provider quality history 公开页面(无评分,只展示趋势)。
- Trust Badge B2B(独立流程)。

### 16.5 暂不做(明确划线)

- 多 provider native API(Anthropic、Gemini 原生)。
- Agent sandbox 测试。
- 公开 provider leaderboard。
- 法律级认证。
- 大规模公开点名供应商。

---

## 17. Hidden Test Set 治理

测试集是产品壁垒,但也是最容易被攻破的部分。设计单独的治理流程。

### 17.1 题目生命周期

```text
Draft → 区分度验证 → Active → Suspected Leaked → Retired
```

- **Draft**:刚写好,未跑过 baseline。
- **区分度验证**:在已知不同等级的模型上跑,看是否能区分。
- **Active**:正式投入使用。
- **Suspected Leaked**:全员满分或异常一致,可能被加入训练集。
- **Retired**:停用,可能后续作为对外公开示例。

### 17.2 题目轮换

- 每个 active 测试集保持 ~50 题。
- 每月引入 10 新题、退役 5–10 旧题。
- 始终保持 ~20% 题完全不出现在任何报告示例、API 输出、营销材料中。

### 17.3 防止 benchmark gaming

- 题目内容、scoring rubric、judge prompt 都不公开。
- 公开的"示例题"和实际使用的题不同。
- 同一题维护多个**等价变体**(变量名、场景、顺序),报告中展示的变体和实际评分用的不一定是同一个。

### 17.4 题目质量度量

每个题维护:

- **区分度**:在已知不同等级模型上的得分差距。
- **稳定性**:同一模型多次跑的方差。
- **泄漏风险**:近期得分异常一致的程度。

低区分度、高方差、高泄漏风险的题自动进入 review 队列。

---

## 18. 版本路线图

### 18.1 阶段 1 — Internal Alpha(Week 1–2)

跑通闭环。详见 16.1。

### 18.2 阶段 2 — Public MVP(Week 3–6)

公开免费 Quick Check。详见 16.2。

KPI:1000 个免费 audit、200 个邮箱收集、5% 用户表达付费意向。

### 18.3 阶段 3 — Paid Standard / Deep(Week 7–12)

详见 16.3。

KPI:首批 50 付费用户、MRR > $1000。

### 18.4 阶段 4 — 持续监控 + 团队(3–6 个月)

详见 16.4。

KPI:10 个团队订阅、Provider quality history 累积可作为长期资产。

### 18.5 阶段 5 — Trust Badge / B2B(6 个月以上)

- 第三方 API 平台主动申请认证。
- 公开 badge 嵌入。
- 定期审计 + 独立报告页面。
- B2B 商业化套餐。

需要先建立产品口碑和方法学的行业认可。

---

## 19. 商业模式

### 19.1 单次报告

| 产品 | 价格 | 内容 |
|---|---:|---|
| Quick Check | Free | 30–60 次测试,Low Confidence 标注 |
| Standard Audit | $9 | 150–400 次测试,完整评分 |
| Deep Audit | $39 | 800–2000 次测试,高置信度报告,PDF |

定价考虑:

- Quick Check 免费用于获客和 SEO。
- Standard Audit 是主流付费档,价格控制在"开发者一杯咖啡 + 一份午饭"的心理价位。
- Deep Audit 服务认真选型的团队,$39 仍低于一个工程师一小时的人力成本。

### 19.2 订阅(持续监控)

| 套餐 | 价格 | 内容 |
|---|---:|---|
| Developer | $19/月 | 3 个 endpoint,每日 quick monitor,7 天历史 |
| Team | $99/月 | 20 个 endpoint,standard monitor,报警,90 天历史 |
| Business | $299/月 起 | 高级报告,团队成员,webhook,无限历史 |

### 19.3 B2B Trust Badge(后期)

| 套餐 | 价格 | 内容 |
|---|---:|---|
| Basic Badge | $199/月 | 每周公开检测,badge 嵌入 |
| Pro Certification | $999/月 | 每日检测,公开报告 |
| Enterprise Audit | 定制 | 深度审计、私有报告、咨询 |

### 19.4 成本结构注意

- 免费 Quick Check 单次成本(token + judge)需控制在 $0.10 以内,否则现金流危险。
- Baseline 刷新是固定运营成本,每周可能数百美元。
- 主力运行 judge 的模型成本是隐藏大头,需要单独预算。

---

## 20. 产品页面文案建议

### 20.1 Hero

```text
Are you getting the AI model you paid for?

Audit any OpenAI-compatible API endpoint for model substitution risk,
degraded routing, long-context shrinkage, and quality drift —
without committing to a subscription.
```

### 20.2 功能点

```text
• Compare endpoint behavior against verified official baselines
• Detect suspicious capability drops and bimodal routing
• Measure long-context retention and tool-call fidelity
• Profile latency patterns and API metadata integrity
• Generate a shareable trust report with confidence labels
• Monitor API quality over time (Team plan)
```

### 20.3 面向开发者

```text
Cheap APIs are great — until you're not sure what model you're actually getting.
Paste your endpoint and run a quick integrity check before connecting it to
your coding agent.
```

### 20.4 面向团队

```text
Continuously monitor your LLM providers for quality drift, degraded fallback,
and abnormal latency — before they impact production.
```

### 20.5 关键的诚实表达

在 Methodology 页面和 Pricing 页面明确说明:

```text
What this product can and cannot do:

✓ We can detect significant deviations from a verified baseline.
✓ We can identify likely patterns of substitution, quantization, or routing.
✓ We provide confidence levels and methodological limitations on every report.

✗ We cannot legally certify the "real" model behind a closed API.
✗ We cannot reliably detect very subtle substitutions (e.g. same-family
  models on simple tasks).
✗ Single audits cannot detect peak-hour degradation — that requires monitoring.
```

这种"诚实表达"在 trust-oriented 产品中本身就是营销资产。

---

## 21. 法律与合规

### 21.1 报告中的表达约束

**禁用**:

- fake / scam / fraud / fraudulent
- definitely substituted / proven to be a different model
- 任何对供应商的法律性指控

**推荐**:

- significant deviation from baseline
- signals consistent with substitution
- elevated substitution risk
- degraded routing pattern observed

### 21.2 公开报告与私有报告的边界(关键)

v1 在这点上太宽松。本版本明确:

**私有报告(默认)**:

- 报告内可以包含具体的 endpoint URL、claimed model 和详细数据。
- 仅本人和被授权的 team 可见。
- 默认行为。

**带 token 的 share link**:

- 链接可分享,但页面**不允许搜索引擎收录**。
- 默认隐藏 endpoint domain(显示 `api.****.com/v1`)。
- 用户可选择显示完整 endpoint(需要二次确认 + 法律声明勾选)。

**完全公开页面**(slug 形式、可被搜索引擎索引):

- 需要严格条件:
  - 用户主动选择公开。
  - 用户声明:被测 endpoint 是 (a) 自己拥有,或 (b) 公开商业服务,且自己有理由怀疑。
  - 报告必须保留 Confidence、方法学说明和"This is not a legal determination"声明。
  - 平台保留以收到投诉时下线公开页面的权利。

**Provider 公开排行榜**:

- 第一版完全**不做**。
- 第二版考虑做,但必须:
  - 只显示**聚合统计**,不显示单次审计结果。
  - 提供 provider **申诉**机制。
  - 记录每次检测的方法、时间和样本量。
  - 允许 provider 提供自检数据反驳。

### 21.3 用户 API Key 合规

用户在提交 audit 前必须勾选:

1. 我有权使用该 API Key 进行测试调用。
2. 我授权本服务在 audit job 期间使用该 Key。
3. 我理解 audit 会消耗 provider 处的 token 配额和费用,由我承担。
4. 本服务承诺:one-time audit 模式下 job 完成立即销毁 Key。

### 21.4 用户数据使用

明确告知:

- 不将用户 prompt、response 用于模型训练。
- 用户 endpoint 名称和 audit 结果**不会**在没有用户授权时出现在排行榜。
- 聚合统计(如"约 X% 用户测试 OpenAI-compatible endpoint")可能在产品营销中使用。

### 21.5 测试 Prompt 透明度

为缓解用户对"我们的服务在 endpoint 上发送了什么"的担忧:

- 公开测试题的**类别**和**示例**。
- 部分 hidden 题保密评分逻辑,但可在用户要求时披露 prompt 内容。
- 在 audit 详情页让用户能看到本次测试发送的所有 prompt(在 job 完成后)。

---

## 22. Abuse Prevention(新增重要章节)

这是 v1 完全缺失的关键章节。如果用户能把任意 API Key 塞进来跑测试,我们会面临几类风险:

- 用户拿**他人**的 Key 来跑(消耗他人额度)。
- 用户拿**泄漏的 Key** 来验证是否还有效。
- 用户用我们当作"匿名调 API"的代理。
- 用户大量自动化跑,把我们当作免费 bench tool。

### 22.1 防护机制

**注册和验证**:

- 免费 Quick Check 也需要邮箱验证。
- 24 小时内免费 audit 次数硬上限(如每 IP / 每邮箱 3 次)。
- 大量请求需付费用户身份。

**Key 滥用检测**:

- 检测短时间内同一 Key 被不同用户提交的情况。
- 检测明显的 Key 模式(如已公开报告泄漏的 Key 前缀)。
- 检测 endpoint 域名异常(如刚注册的域名、已知 phishing 域名)。
- 触发可疑信号时:暂停 audit、要求二次验证、人工 review。

**预算硬上限**:

- 每个 audit job 设 cost cap(美元金额),超出立即中止。
- 用户级别每日总 cost cap。
- 异常超出时报警并暂停账号。

**测试请求特征**:

- 我们发送的请求与"正常使用"差异明显(高度结构化、特定题型),不易被用作通用代理。
- 但仍需限制每次 audit 中可发送的 token 总量,防止用作压力测试或盗刷。

**Provider 合作**:

- 长期考虑:与主流 API 平台建立联系,在我们检测到可疑 Key 时通知 provider。
- 这同时是对 provider 的服务价值,有助于 B2B 转化。

### 22.2 ToS 中的关键条款

- 用户保证有权使用所提交的 API Key。
- 禁止用本服务测试不属于用户的私有 endpoint。
- 禁止使用本服务作为 API 调用代理。
- 平台保留任何时候终止可疑 audit 的权利。

### 22.3 Abuse Signal 处理

技术实现见 14.9 AbuseSignal 表。处理流程:

```text
信号触发 → 严重程度分级 → 自动行动(限速/暂停/封号)+ 通知人工 review
```

人工 review 是必要的,因为自动判定误伤会损害用户体验。

---

## 23. 与 FlowAPI 的关系

### 23.1 方案 A:FlowAPI 工具页

路径示例:`flowapi.net/tools/model-integrity-check`

优点:

- 直接给 FlowAPI 引流。
- 强化 FlowAPI 透明可信定位。
- 开发成本低。

缺点:

- 用户可能认为 FlowAPI 既当运动员又当裁判,**特别是当检测结果有利于 FlowAPI 时**。
- 检测竞品时容易被认为有利益冲突。
- 如果想做 Trust Badge B2B,其他 provider 不太可能接受 FlowAPI 作为认证方。

### 23.2 方案 B:独立品牌

候选域名:ModelTrust.dev、APIAudit.ai、ModelIntegrity.ai

优点:

- 更中立,更适合做 trust badge。
- 更容易服务其他 API 平台。

缺点:

- 新品牌冷启动困难。
- 需要单独获客。

### 23.3 推荐策略

**两阶段策略**:

1. **阶段 1**:在 FlowAPI 上以"工具页"形式上线,验证需求、积累 SEO、获得首批用户。**报告页明确标注与 FlowAPI 的关系**(不掩盖)。在检测 FlowAPI 自身时使用第三方观察员或开放方法学,主动披露利益冲突。

2. **阶段 2**(数据验证 PMF 后):拆分到独立品牌,FlowAPI 上保留入口但报告生成走独立站点。这时再启动 B2B Trust Badge。

---

## 24. 核心壁垒

本产品壁垒**不在于调用模型**(任何人都能做),而在于:

1. **Hidden test set 的质量**和持续治理(见第 17 节)。
2. **官方 baseline 的覆盖、新鲜度和版本管理**。
3. **归因引擎**:从原始信号到风险类型的可解释推断。
4. **Provider quality history**:长期累积的时间序列数据,这是无法被新进入者短期复制的。
5. 真实开发场景的 coding eval(对 vibe coding 用户特别有吸引力)。
6. 报告的解释能力和方法学透明度。
7. 用户对 Key 安全的信任(一旦出事很难恢复)。
8. Trust badge 和行业认可(后期)。

**最长期的护城河是 #4 Provider quality history**。一次检测只能说明当下状态,长期监控才能发现高峰期降级、随机 fallback 和供应商质量波动。

---

## 25. 成功指标

### 25.1 MVP 阶段(Week 3–6)

- Landing page conversion(visitor → started audit):> 8%
- Quick Check 完成率:> 60%
- 报告分享率(生成 share link):> 15%
- 邮箱收集量:1000+
- 用户表达 Standard Audit 付费意向比例:> 5%

### 25.2 付费阶段(Week 7–12)

- Free → Paid 转化:> 2%
- Standard Audit purchase rate(注册用户):> 8%
- Audit completion rate:> 85%
- Average requests per audit:Standard > 200
- 重复 audit 率(同用户多次):> 25%
- MRR 目标:Week 12 > $2000

### 25.3 持续监控阶段(3–6 个月)

- Saved endpoint rate:> 15%
- Alert subscription rate:> 30%(订阅用户中)
- 月留存率:> 70%
- B2B 试点客户:3–5 家 API 平台。

### 25.4 长期指标

- Provider quality history 累积:> 100 个 endpoint × 90 天数据。
- 至少 1 次"我们的报告影响了 provider 行为"的可验证案例(用于 PR)。

---

## 26. 第一版开发任务清单

### Backend

- [ ] 用户注册 / 登录(magic link)
- [ ] Endpoint 表 + API key KMS 加密
- [ ] Audit job 表 + 状态机
- [ ] Celery + Redis 异步任务框架
- [ ] OpenAI-compatible adapter(流式 + 非流式)
- [ ] params_hash 计算和持久化
- [ ] TestCase 表和初始 48 题数据
- [ ] BaselineSnapshot 采集脚本(可手工触发)
- [ ] AuditResult 存储和并发执行
- [ ] LLM-as-judge 集成
- [ ] Scoring Engine(7 维度)
- [ ] Attribution Engine(规则版本,R1–R9 判定)
- [ ] AuditFinding 生成
- [ ] Report Generator(HTML + Markdown + JSON,PDF 后置)
- [ ] Share link(带 token)
- [ ] Stripe 接入(Week 7+)
- [ ] Abuse Detection 基础规则
- [ ] Budget enforcement

### Frontend

- [ ] Landing page
- [ ] Audit form(三步:endpoint → 模式 → 预算确认)
- [ ] Cost estimation 展示
- [ ] Job progress page(SSE 或轮询)
- [ ] Report page
- [ ] Share page(脱敏)
- [ ] Methodology page
- [ ] Pricing page
- [ ] FAQ + Legal pages

### Eval / Data

- [ ] 编写 48 个 MVP 测试题
- [ ] 区分度验证(在 5 个已知模型上跑)
- [ ] 题目轮换流程文档
- [ ] 官方 baseline 首轮采集
- [ ] Judge rubric 设计

### Security & Ops

- [ ] KMS 集成
- [ ] 日志脱敏(API key、prompt 内容选项)
- [ ] One-time key 自动销毁
- [ ] Budget hard limit
- [ ] Rate limit(IP、用户、endpoint)
- [ ] Abuse signal 处理
- [ ] 数据备份和恢复
- [ ] 监控和报警(系统层)

### Marketing

- [ ] Hero 文案 + screenshots
- [ ] Methodology 页面(关键!这是信任建立)
- [ ] 与 FlowAPI 关系披露
- [ ] 首批种子用户邀请

---

## 27. MVP 最终交付形态

用户视角:

```text
1. 进入 model-integrity-check 页面
2. Paste your API endpoint, API key, model name
3. Choose mode: Quick Check (free) / Standard Audit ($9)
4. Confirm cost estimate
5. Watch progress (2–15 minutes)
6. Get a structured risk report:
   • Integrity Score + Confidence
   • 7 dimension breakdown
   • Suspected risk type (R1–R9) with evidence
   • 3–5 representative test cases (side-by-side)
   • Methodology notes
7. Share, download (PDF/MD/JSON), or save endpoint for monitoring
```

报告核心内容:

- 总分 + 风险等级 + 置信度
- 7 维度评分
- 关键 finding 列表(具体异常)
- 怀疑的风险类型 + 证据 + 替代解释
- 代表性测试案例对比
- Latency 和 token 统计
- 建议下一步操作
- 方法学说明和局限

建议操作示例:

```text
Recommended Action:
This endpoint shows signs of routing inconsistency. We observed bimodal
score distribution on coding tasks, suggesting approximately 25–35% of
requests may be routed to a weaker model.

Do not use this endpoint for production coding workflows without further
verification. Acceptable for non-critical text generation if cost savings
justify the risk.

Suggested next steps:
  1. Run a Deep Audit to confirm with higher confidence.
  2. Test at different times of day to check for peak-hour degradation.
  3. Compare against a Standard Audit of the official endpoint as control.
```

---

## 28. 最终结论

这个 SaaS 的本质不是模型 benchmark,而是 **LLM API 市场中的信任基础设施**。

它抓住了 API 平台爆发后的核心矛盾:**用户想要更便宜的 API,但不确定到底买到了什么模型。**

第一版必须聚焦:

1. OpenAI-compatible endpoint。
2. Vibe coding 用户的真实痛点。
3. 快速、低成本、可解释的 Integrity Check。
4. 严格基于**分布对比**而非单点对比的方法学。
5. 可分享、可解释、合规边界清晰的报告。
6. 必须从一开始就做好 Abuse Prevention 和 法律合规设计。

长期方向:**LLM API Trust Infrastructure**。让开发者和企业不只比较价格,还能比较可信度、稳定性、模型真实性风险。

最有价值的长期资产是 **Provider Quality History**——这是任何新进入者无法短期复制的时间序列数据。所以即使商业化前期不顺,**持续监控数据本身**就是壁垒和未来的杠杆。

---

## 附录 A:v1 → v2 关键变更总结

| 章节 | v1 → v2 主要变更 |
|---|---|
| 方法论 | 引入分布对比、控制变量、归因分析三层。降级 logprobs 和 streaming 指纹的地位。 |
| 风险分类 | 从 7 类扩展到 9 类(增加 R8 系统提示注入、R9 缓存重放),并加入"风险 × 方法"映射表和"能力边界"披露。 |
| 评分 | 调整维度权重(Behavioral 降、Consistency 升)。Low Confidence 强制限制风险等级输出。引入判定决策树。 |
| Hidden Test Set | 新增第 17 节,完整治理流程:生命周期、轮换、防 gaming、质量度量。 |
| MVP | 收紧并拆分为 Week 1–2 Alpha / Week 3–6 Public / Week 7–12 Paid 三段。 |
| 数据模型 | 新增 BaselineSnapshot、AuditFinding、ProviderQualityHistory、AbuseSignal 四张表。 |
| 法律合规 | 重写,明确私有报告 / share link / 完全公开三档边界。 |
| Abuse Prevention | 新增第 22 节(v1 完全缺失)。 |
| FlowAPI 关系 | 加入利益冲突披露和两阶段策略。 |
| Promptfoo | 明确 MVP **不**集成,自研 Runner。 |
| 评分示例和报告示例 | 更详细,展示归因和证据。 |
