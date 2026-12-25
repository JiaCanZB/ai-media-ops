# ai-media-ops（v0.0.11）

> 当前版本：`v0.0.11` ｜ 变更记录见 [CHANGELOG.md](./CHANGELOG.md) ｜ 配套框架文档：<https://github.com/JiaCanZB/ai-media-automation-public>

AI 自媒体运营系统的**可运行中枢**。

- **控制面中枢**（`app/hub/`）：借鉴 DeepSeek Super-Agent 架构（Router-Worker、快慢路径分流、线程上下文直通、计算与状态分离、Watchdog 自动恢复），负责调度、状态机、任务队列、健康检查、自愈、熔断、预算护栏与风险闸门。
- **中枢三套 AI 工具**（`app/tools/`）：**GrokBot**、**Muse** 与 **DeepSeek** 作为**三套平级的全栈 AI 工具**挂载在中枢核心位置上——**不是分工，各自均支持全流程各环节**，支持单选切换、互备降级与三工具对照赛马。

---

## 离线周环比诊断（未发布）

关注人数增加时，先看曝光和每千曝光涨粉各自的变化。以同一来源、同一平台的 24 小时读数为例，比较第 50 周和第 49 周：

```bash
python3 -m app.cli trend --platform douyin --window 24h --source batch --week 2026-W50
```

把 `batch` 替换为本地来源代号。命令只读 `OPS_DB` 指向的运营库（默认 `data/ops.db`），用 `contents.id = metrics.content_id` 关联内容。请确保一个来源只代表同一账号和流量口径，使用固定观察窗口。采集仓的 Markdown 交接不会自动填充这两张表。输出为 JSON，不回显内容 ID、来源或原始记录，不调用模型或平台。

- 省略 `--week` 时使用最近结束的 UTC 周和它的前一周。平台、窗口、来源精确匹配。仅计算两周内有可解析采集时间且关联内容 ID 非空的读数。同一内容有多次读数时只计入最新采集时点所属周，跨周补录也只算一次。
- 两周各至少 3 条不同内容，才输出 `ready` 和 `change`。同一最新时点的重复读数只算一次，若曝光、涨粉或点击有冲突，或曝光非正、涨粉缺报、计数无效，则返回 `insufficient_data`，不输出变化值。先查各周的 `conflicting_contents`、`invalid_contents` 和 `next_step`。
- `change.from_impressions` 为曝光差乘以前周每次曝光的涨粉量，`from_efficiency` 为实际涨粉差减去曝光项。例如前周 3,000 曝光涨 30 粉，本周 6,000 曝光涨 45 粉，总涨粉多了 15，其中曝光贡献 +30，效率变化贡献 −15。此时先复核受众匹配和关注引导。拆分只描述变化，无法证明因果。
- 点击率按总点击除以总曝光计算，`ctr_percentage_points` 表示两周相差多少个百分点。缺少点击数或点击数超出 0 至曝光量时，该差值为 `null`，仍可比较涨粉。真实零涨粉正常参与计算。

无需业务数据即可复验合成案例，执行 `python3 -m unittest tests.test_trend -v`。

## 接收外部采集档（v0.0.7 补充）

[数据采集与反馈仓](https://github.com/JiaCanZB/ai-media-data-feedback-public)负责生成 Markdown 快照与交接回执。本仓拿同目录的 `01-snapshot.md` 和 `02-transfer.md` 做接收、口径对齐、分析、反馈和下一步创意 Brief：

```bash
python3 -m app.hub.feedback_ingest --transfer /path/to/02-transfer.md --out output/received
```

程序先核对项目、修订、模式和快照 SHA-256，再写 `analysis.md`、`feedback.md`。自营有同口径证据才写 `creative-brief.md` 和待审的 `creative-draft.md`；缺证或有冲突会停在待补证。不采集平台数据、不发内容或改经营规则。只将聚合证据传入，避免把原始导出和凭据放进 Git。

### 可选接入下一期选题（v0.0.10 补充）

选题仓使用同一项目的匿名快照、独立批准的聚合画像与素材条件生成原创选题，输出 `topic-handoff.md`、`topic-card.md` 与 `topic-radar.svg`。保留三者原文件名及同一目录：

```bash
python3 -m app.hub.feedback_ingest --transfer /path/to/02-transfer.md \
  --topic-handoff /path/to/topic-handoff.md --out output/received
```

运营仓核对本项目和采集修订、两份原始交接摘要、选题卡和雷达图摘要、已存在的证据编号与主号增长基线。选题存在时用于下一期 Brief 与拍摄草稿。未就绪只回传分析和待补证，不降级为自动出稿；篡改、缺文件、错项目或错修订拒收。省略参数则原有入口不变。离线交接只输出稿件，不自动发布。

### 单项目闭环验收

将两个仓库的待交付版本放在相邻目录，从 `ai-media-ops` 根目录执行：

```bash
python3 scripts/verify_feedback_loop.py --collection-repo ../ai-media-data-feedback
```

命令在新建临时目录中用抖音、TikTok 的合成数据跑通两路采集、Markdown 交接、接收分析、反馈方案与抖音指定目标的创意草稿。它逐份回读并核对六个 Markdown 文件的项目、修订和 SHA-256 引用，确认最终稿处于待验收状态且未获发布授权。通过时输出 `status: passed`、项目修订及最终稿摘要，失败时返回非零退出码。每次版本更新后重跑，保留输出供验收。此命令验证离线流程，真实账号连接和平台授权需另行验证。


可复制使用：[数据反馈到内容创作模板](docs/templates/creative-draft.md) · [合成验收草稿](docs/examples/creative-draft.sample.md)。

## 当前实现范围

| 状态 | v0.0.11 的范围 |
|---|---|
| 已实现 | 选题打分、写稿、质检、复盘与规则提案。三层五组离线演示支持 Super-Agent 裁决、限次返工、补审、隔离与紧急升级。保留两组演示与 Laya/Jev 模拟判断。 |
| 人工参与 | 下达任务、接收结果、处理万分紧急的事件。对外发布仍由人掌握，验收不触发发布。 |
| 能力边界 | 当前以本地规则实现裁决。媒体制作、平台直连发布、指标自动回传和真实事故监测尚未接通。七个平台已有适配规则。 |

**人工只在三个节点参与**。你下达任务并明确目标与授权范围，最后接收结果。执行期间由最高层 Super-Agent 负责判断、回派、复审与隔离。只有已确认、影响仍在持续、尚未控制且必须立即由人干预的紧急事件，才打断你。

普通异常的 `escalate` 表示组内上报给 Super-Agent。缺证先重查，缺单先补审，错版找回匹配报告。无法安全解决时，仅隔离受影响的任务，保留原因供结果汇总。程序不会自行发布、越权执行或把隔离稿当成合格结果。

可直接验证[五组返工与验收](#v006五个执行组与返工闭环)和[普通脚本重新质检](#脚本重写与重新质检)。

## 判断决策层：Laya / Jev（v0.0.4 设计补充）

**Laya 和 Jev 是同一层的两个平行后端，相互可替代，不是前后两道审核。** 两者回答事先定义的选择题、评分题和是非题，输出结构化结果，不负责写稿或执行操作。既有的 GrokBot / Muse / DeepSeek 三工具仍按原设计平行可替换；新增的是专用的判断层，不替换三工具。

| 后端 | 能力与使用方式 |
|---|---|
| **Laya** | 开源、可自托管的 System 1 决策模型。有多语种权重；可用 Python SDK 加载模型后调用 `predict(state, questions)`，或部署自己的 HTTP 服务。常用题型是 `choice`、`score`、`noul`；准备好本地权重和依赖后可在本地推理，适合需要保留在内部的素材。[项目与 Quickstart](https://github.com/NandhaKishorM/laya#quickstart) |
| **Jev** | TypeSafe AI 的托管 System One 模型。把业务状态与命名问题交给 API，取回类型化的选择、评分和是非判断及概率信息。可用 TypeSafe 的 `systemOne`，或带授权密钥调用 Vercel AI Gateway 的 `POST /v1/evaluate`（Gateway 用 `boolean` 表示是非题）。[TypeSafe 模型介绍](https://typesafe.ai/blog/introducing-system-one-models-and-jev) · [Gateway 接入指南](https://vercel.com/changelog/ai-gateway-now-supports-typesafe-clients-and-http-api-for-jev) |

### 工程接入约定（拟议，不是当前 CLI）

- **统一请求和结果。** 调用方只传最小业务状态、问题类型和限定选项；适配器统一返回 `value`、可选 `confidence`、`status`（`ok` / `uncertain` / `unavailable`）、实际后端与模型版本。概率与置信度不可直接跨模型比较：用同一批人工标注样本分别校准，保留各自缺失的字段，不伪造分数。
- **同一任务只需一个主后端。** 按环境选择 Laya 或 Jev。超时、服务不可用或响应无效时，只在数据允许且备用可用的前提下切一次；两边都不可用、低置信、拒答或规则冲突时交 Super-Agent 裁决。
- **先接一个小场景。** 例如把「脚本摘录、分发平台、已有质检信号」交给判断层，在「继续质检、缺证据退回、上报最高层」里选一个。由代码校验返回值并执行路由；保留硬规则与发布权限限制。发往托管服务的字段先脱敏，不传密钥、订单联系信息或未获授权的素材。
- **上线前只记录建议。** 对同一组标注样本比较误放率、人工复核率、延迟与成本；记录实际后端、版本、耗时与是否切换，不把原始敏感输入写进常规日志。

**交付状态：v0.0.5 已加入 Laya/Jev 离线模拟，只验证判断路由；未安装真实模型、未接 API，不改变 `--tool`。**

## 快速上手：无密钥 Mock 演示

`demo` 是模拟业务演示，不是强制离线模式。它会尝试指定工具；若在配置了真实密钥的环境中启动，可能调用远程服务并产生费用。下面在**没有 `.env` 的干净检出**中清空继承的环境变量，再运行 Mock 演示。无需安装额外依赖，也不使用真实密钥。

在代码库根目录运行：

```bash
(
  if [ -e .env ]; then
    printf '%s\n' '已有 .env：请换到干净检出运行，勿改现有配置。' >&2
    exit 1
  fi
  env -i PATH="$PATH" HOME="$HOME" OPS_TOOL=mock OPS_FALLBACK_TOOL=mock python3 -m app.cli demo
)
```

每次演示在 `data/demos/run-*/` 创建独立数据库、周报和提案。终端会显示实际路径；演示不会重用旧数据或覆盖工作库的导出。日常工作库由 `python3 -m app.cli init` 初始化。运行单元测试请使用：

```bash
env -i PATH="$PATH" HOME="$HOME" python3 -m unittest discover -s tests -v
```

只依赖 Python 3.10+ 标准库。接入真实远程 AI 工具（`httpx`）时再装：`pip install -r requirements.txt`。

---

## v0.0.6：五个执行组与返工闭环

每组有 1 个传输 Agent（第二层）和 1–2 个可配置的执行 Agent（第三层），Super-Agent 仍在最高层。数据 → 创意 → 制作 → 审核 → 验收；各组通过传输 Agent 向 Super-Agent 上报。可修问题带证据退回创意，再制作、再审核，不能沿用旧报告。

在无 `.env` 的干净检出运行：

```bash
env -i PATH="$PATH" HOME="$HOME" OPS_TOOL=mock OPS_FALLBACK_TOOL=mock python3 -m app.cli workflow-demo --scenario rework
env -i PATH="$PATH" HOME="$HOME" OPS_TOOL=mock OPS_FALLBACK_TOOL=mock python3 -m app.cli workflow-demo --scenario invalid-audit
```

| 场景 | 返工次数 | 最终状态 | Super-Agent 的处理 |
|---|---:|---|---|
| `normal` | 0 | `ready_for_acceptance` | 第 1 版通过，交付结果 |
| `rework` | 1 | `ready_for_acceptance` | 退回创意，纠正错图和片尾字幕，第 2 版复审通过 |
| `stale-audit` | 1 | `ready_for_acceptance` | 拒用第 1 版报告，从本项目取回第 2 版报告并校验摘要 |
| `missing-audit` | 0 | `ready_for_acceptance` | 对当前稿补审一次，拿到有效报告后才验收 |
| `invalid-audit` | 1 | `ready_for_acceptance` | 原审核结论矛盾，弃用问题清单，重新制作并审核第 2 版 |
| `rework-exhausted` | 2 | `super_blocked` | 返工用尽，隔离第 3 版，记录 `rework_limit` |
| `high-risk` | 0 | `super_blocked` | 隔离未发布的高风险稿，记录 `risk_blocked` |
| `missing-evidence` | 0 | `super_blocked` | 重查一次仍缺证，记录 `missing_evidence`，不生成草稿 |
| `emergency` | 0 | `awaiting_human` | 模拟已确认、未受控的持续事故，停止流程并登记一条紧急任务 |

在 `data/demos/workflow-*/workflow_trace.json` 中查看 `super_decision`。只有 `human_intervention=true` 才代表中途需要人介入。`workflow.db` 的任务表保存执行进度，`super_blocked` 是隔离记录，`awaiting_review` 是紧急记录。详见[验收查询](https://github.com/JiaCanZB/ai-media-automation-public/blob/main/10-execution-plan.md#五组工作流验收)。

`--max-reworks` 可设 0–10，默认 1，`rework-exhausted` 默认 2。设为 0 时不返工，`stale-audit` 会提前触发返工上限。可重复指定不同组的人数，例如 `--workers creative=1 --workers audit=1`。使用 `--decision-case` 时需同时指定 `--decision-backend laya` 或 `jev`，只模拟是否交审核。

样本为虚构裸石，主备工具均须设为 `mock`，不能配置密钥或 Webhook。演示不联网、不生成媒体、不发布，也不接入生产调度器。重跑会另建项目，不会修改历史项目。

## 脚本重写与重新质检

普通 `write` 和 `qc` 使用工作库的 `contents` 表。对同一条内容再次写稿时，按以下顺序核对。

1. `write` 成功后状态回到 `in_review`，同时清空 `qc_report_json`、`qc_by`、`qc_at` 和 `gate_decision`。工具返回空白或非文本正文时保留原稿和原记录。
2. `qc` 要求模型返回布尔值 `passed` 和字符串数组 `issues`。只有 `true`、空问题列表且硬规则通过才算质检合格。字符串 `"false"`、字段缺失或结论与问题列表冲突均会被拦截。非阻断建议写入 `suggestions`。
3. 质检回写前再次核对脚本、Brief、平台及选题等字段。如输入已变更，旧结论不会写入。核对新稿后重新运行 `python3 -m app.cli qc --content "$CONTENT_ID"`，其中 `CONTENT_ID` 为当前内容编号。闸门的 `can_deliver` 决定能否交付。质检失败、未知风险或高风险均不可交付，队列任务记为 `super_blocked`。

## v0.0.5 兼容入口：三层、两组 Agent

```text
最高层   Super-Agent                 定目标、授权、裁决
             ↓ 授权 / 裁决  ↑ 升级 / 交付
传输层   内容组协调 Agent  ⇄  质检组协调 Agent
             ↓ 派发 ↑ 回传         ↓ 派发 ↑ 回传
基础层   写稿／补证 Agent       质检 Agent
```

| Agent 层级 | 输入与职责 | 输出与权限 |
|---|---|---|
| L1 最高层 Super-Agent | 接收目标，设置优先级、项目组范围与验收标准；裁决跨组、低置信或超权限问题 | 向传输层交付授权任务或裁决；不替代人工发布授权 |
| L2 传输层 Agent | 接收目标、依赖与产物；在本组授权内判断、下派、跟踪及跨组交接 | 向基础层发限定任务；向其他传输 Agent 交接允许的产物；异常带上下文向上报 |
| L3 基础层 Agent | 执行传输层交给本组的任务 | 回交产物、证据或阻塞；不跨组派发、不扩大权限 |

项目组是横向边界，不是第四层。调度器、数据库、队列、Watchdog 和风险闸门是三层共用的运行底座。GrokBot、Muse 与 DeepSeek 仍是平行可替换的执行能力，不是三个层级。Laya/Jev 仍只作为传输层的可互换判断候选，演示以可复现的本地规则替代真实模型。

`app/hub/project_agents.py` 的演示定义了内容、质检两组。默认写稿 → 按授权交接 → 质检 → 交付验收。缺少证据时，内容组传输 Agent 上报，Super-Agent 回派补证，基础层补入明确标记的演示样本并重写后再交接。高风险稿件被隔离，不产生已发布状态。

在无 `.env` 的干净检出中运行：

```bash
env -i PATH="$PATH" HOME="$HOME" OPS_TOOL=mock OPS_FALLBACK_TOOL=mock python3 -m app.cli project-demo --scenario normal
env -i PATH="$PATH" HOME="$HOME" OPS_TOOL=mock OPS_FALLBACK_TOOL=mock python3 -m app.cli project-demo --scenario low-confidence
env -i PATH="$PATH" HOME="$HOME" OPS_TOOL=mock OPS_FALLBACK_TOOL=mock python3 -m app.cli project-demo --scenario high-risk
```

每次写入独立的 `data/demos/project-*/`，含 `project.db` 和 `project_trace.json`。追踪包含项目、消息序号、发送者、接收者、状态及相关任务/产物 ID。项目编排仍是有界的离线命令；可配置多项目、跨进程恢复及部署是后续工作，现有通用调度器未改为三层运行模式。

### Laya/Jev 离线判断

默认仍走原有本地规则。显式选择 `--decision-backend laya` 或 `jev` 后，内容组先确认有证据，再调用该后端的本地模拟器；继续的含义是「交给质检」，不是放行。可在无密钥干净检出中复现：

```bash
env -i PATH="$PATH" HOME="$HOME" OPS_TOOL=mock OPS_FALLBACK_TOOL=mock python3 -m app.cli project-demo --decision-backend laya --decision-case primary-unavailable
```

| `--decision-case` | 预期结果 |
|---|---|
| `ok`（默认） | 只使用指定主模拟后端 |
| `primary-unavailable` / `primary-invalid` | 主后端超时或返回无效，只切一次到另一边；方向可反转 |
| `both-unavailable` | 两边失败，由最高层检查交接条件 |
| `uncertain` / `human-review` | 不再切换后端，由最高层决定是否交质检 |

`project_trace.json` 记录判断尝试与最高层决定。证据检查通过后，低置信、模型建议人审或双后端不可用，均可由 Super-Agent 回派独立质检，不能直接判定合格。工作流不会生成普通人工审核单。

### 控制面模块

| 模块 | 文件 | 作用 |
|---|---|---|
| 状态机 | `app/hub/state.py` | 任务状态与合法流转，非法流转直接拒绝 |
| 任务队列 | `app/hub/tasks.py` | 幂等键、领取、流转、重试退避、死信 |
| 自愈 | `app/hub/heal.py` | 熔断器、预算护栏、自动降级、异常自动暂停 |
| 健康检查 | `app/hub/health.py` | 队列积压、失败率、预算、熔断、暂停状态 |
| 风险闸门 | `app/hub/gates.py` | 低风险可交付 / 中风险由中枢抽检 / 高风险隔离 |
| 执行器 | `app/hub/runner.py` | 队列领取、环节分发与失败重试推进 |
| 调度 | `app/hub/scheduler.py` | 定时任务、全局暂停、异常捕获与本地日志 |

### 中枢三套 AI 工具（非分工，平级全能）

| 工具 | 文件 | 定位与能力 |
|---|---|---|
| **GrokBot** | `app/tools/grokbot.py` | 第一套中枢全栈 AI 工具：覆盖 `score` / `write` / `qc` / `report` / `learn` 全部环节 |
| **Muse** | `app/tools/muse.py` | 第二套中枢全栈 AI 工具：与 GrokBot 平级，同样覆盖 `score` / `write` / `qc` / `report` / `learn` 全部环节 |
| **DeepSeek** | `app/tools/deepseek.py` | 第三套中枢全栈 AI 工具：与 GrokBot/Muse 平级，支持前缀缓存统计（`cache_hit_tokens`）与可选 Thinking 推理模式 |
| Mock | `app/tools/mock.py` | 离线确定性工具：保证无密钥也能完整跑通与最终兜底 |
| 工具路由 | `app/tools/hub_router.py` | 负责单选切换、预算/熔断时平级互备降级、`compare` 多工具赛马及 `traces` 全链路追踪 |

> `learn` 将规则与提示词提案写入 `learnings`，工作库默认导出到 `data/exports/proposals.md`。`approve` 只登记批准，规则和提示词仍需人工核验并更新。不同数据库的编号会重复，请勿用演示库提案编号审批工作库。原 `app/engines/` 目录保留为向后兼容转发层。

---

## v0.0.10：跨仓交接、预算与降级

- 采集仓只交接当前修订的 `01-snapshot.md` 和 `02-transfer.md`。相同目标的分子和分母须来自同来源、同一观测时点。晚到的不完整读数不覆盖已有完整证据；多个完整候选或缺证只交分析与反馈，不生成创作稿。
- 中枢对真实工具每次调用都按同一 `OPS_DB` 的 UTC 日预算先预留，再请求。报价使用输入 UTF-8 字节数加协议余量、输出上限及配置费率。零预算、余量不足或费率/上限未配置不会发请求并继续备用路由。可确认用量会记账并释放预留，即使返回内容不能使用；超时或未提供完整用量时保留当日占额。报价不能代替服务商账单，不同数据库不会共享预算。
- 重试、降级、熔断、暂停、Watchdog 均只写本地日志。紧急演练仅验证本地事故任务登记，不发送任何外部通知；发布等外部动作仍需独立授权。

见 [v0.0.10 离线复测](docs/acceptance-v010.md)。

## v0.0.9：指定涨粉目标与 DeepSeek 1214

采集交接仍由本地规则核验；接收命令不调用模型。涨粉目标按平台、项目内账号代号、UTC 窗口与流量口径精确匹配，指标固定为每千独立观众新关注数。主号缺证、有两条同口径候选或快照含隔离问题时，只输出分析和反馈，不借用店铺、旧窗口、点赞率或不同流量口径。未指定目标且有多个自营范围时，也只反馈。新版输出目录按目标隔离，同一目标复跑可追踪，未覆盖旧版产物。

```bash
python3 -m app.hub.feedback_ingest --transfer /path/to/02-transfer.md --out output   --target-platform douyin --target-account PROJECT_ACCOUNT_ALIAS   --target-start 2026-12-14T00:00:00Z --target-end 2026-12-14T01:00:00Z   --target-cohort organic
```

实采请用同一采集项目内实际生成的代号；全量流量未分割时不能标成 `organic` 或 `paid`。无唯一有效证据时不生成 Brief 和草稿。

[DeepSeek V4.1-Flash-1214](https://api-docs.deepseek.com/zh-cn/news/news261214/) 在官方服务仍用 [`deepseek-flash`](https://api-docs.deepseek.com/quick_start/pricing/)。本仓将其作为已有平级文本工具的可选配置；默认 Mock，不接入电脑操作、自动发布或视觉输入。提供明确的 [Thinking 开关](https://api-docs.deepseek.com/guides/thinking_mode/)、可选推理力度、输出上限（128–8192，默认 2048），不接受截断结果或未请求的工具调用。DeepSeek 未显式开启、未填正数输入和输出价格或未配置有效接口时不会发请求。输入／输出按每千 Token 人民币配置；缓存价未填时按普通输入价估算。计费统计是记录值，不是支付方账单。接口更新沿用滚动别名，不保证以后固定在 1214；做对照时记日期和接口返回的服务信息。

要比较质量，先用相同的合成审核/写作输入和 Mock 验证业务契约；经授权后才用独立测试库开启远程对照，记录证据引用准确率、结构合格率、用时、降级和成本，不送真实样表。平台连接、模型线上表现与实际价格均未在离线验收中验证。

## 接入真实工具（GrokBot / Muse / DeepSeek）

复制 `.env.example` 为 `.env` 后按需填写一套或多套工具：

```bash
# 可选 mock、grokbot、muse、deepseek。注释单独成行，避免被读成配置值。
OPS_TOOL=deepseek
# 主工具不可用时尝试的备用工具
OPS_FALLBACK_TOOL=grokbot

# 工具 1：GrokBot
GROKBOT_BASE_URL=https://api.x.ai/v1
GROKBOT_API_KEY=
GROKBOT_MODEL=
GROKBOT_PRICE_IN_PER_1K=0
GROKBOT_PRICE_OUT_PER_1K=0
GROKBOT_MAX_TOKENS=2048

# 工具 2：Muse（OpenMuse / MUSE 等兼容接口）
MUSE_BASE_URL=
MUSE_API_KEY=
MUSE_MODEL=
MUSE_PRICE_IN_PER_1K=0
MUSE_PRICE_OUT_PER_1K=0
MUSE_MAX_TOKENS=2048

# 工具 3：DeepSeek（保持 0 时不发送远程请求）
DEEPSEEK_ALLOW_REMOTE=0
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=deepseek-flash
DEEPSEEK_PRICE_IN_PER_1K=0
DEEPSEEK_PRICE_CACHE_HIT_PER_1K=0
DEEPSEEK_PRICE_OUT_PER_1K=0
DEEPSEEK_THINKING=0
DEEPSEEK_REASONING_EFFORT=low
DEEPSEEK_MAX_TOKENS=2048
```

---

## 常用命令

```bash
python3 -m app.cli init                                  # 初始化工作库
python3 -m app.cli seed --platform douyin                # 仅测试库：生成示例 ID 后再打分、写稿和质检
python3 -m app.cli report --week 2026-W50                # 可选：指定 ISO 周
python3 -m app.cli demo                                  # 演示；无密钥方式见上文
python3 -m app.cli tools                                 # 查看 GrokBot / Muse / DeepSeek 状态
python3 -m app.cli traces                                # 查看 Super-Agent 执行追踪
python3 -m app.cli note    --task TK-xxx --text "..."    # 线程直通：向活跃任务注入补充指令
python3 -m app.cli score   --topic T-xxx [--tool deepseek]
python3 -m app.cli write   --content C-xxx [--tool ...]
python3 -m app.cli qc      --content C-xxx [--tool ...]
python3 -m app.cli compare --step write --content C-xxx  # GrokBot / Muse / DeepSeek 对照赛马
python3 -m app.cli health                                # 健康报告
python3 -m app.cli pause / resume                        # 一键暂停 / 恢复
python3 -m app.cli run                                   # 启动调度循环（Ctrl+C 退出）
```

---

周报默认统计当前 UTC 周（周一至周日）；可用 `--week YYYY-Www` 查看过去某周。指标按采集时间、内容按创建时间、成本按记账日期归入对应周。当前周报没有全库累计口径。

## 安全底线（写死在代码里）

1. **高风险内容永不自动发布**（`gates.py` 常量，不靠人记）。
2. **发布权由人掌握**。中枢交付结果，当前没有自动打包或平台发布入口。
3. **不写爬虫**：指标靠后台导出与第三方数据工具导入。
4. **密钥不入库**：`.env` + `.gitignore`。
5. **一键暂停**：`pause` 后调度与任务领取全部停摆，`resume` 才恢复。

---

## 目录

```
ai-media-ops/
├── app/
│   ├── config.py  db.py  notify.py  cli.py
│   ├── hub/       state.py tasks.py heal.py health.py gates.py runner.py scheduler.py
│   │              group_workflow.py project_agents.py decisions.py
│   ├── tools/     base.py mock.py grokbot.py muse.py deepseek.py hub_router.py
│   ├── engines/   （向后兼容转发至 app/tools/）
│   ├── agents/    scorer.py writer.py qc.py analyst.py learner.py
│   ├── prompts/   writer_v1.md scorer_v1.md qc_v1.md learner_v1.md
│   └── rules/     scoring_weights.json bans.json platforms.json
├── data/          ops.db  exports/  assets/
├── tests/         test_smoke.py test_group_workflow.py test_project_agents.py test_decisions.py
├── VERSION  CHANGELOG.md  .env.example  .gitignore  requirements.txt
└── README.md
```

## v0.0.11 候选：合成实验闭环

新增仅模拟的发布回执、对账、时间留出校准、同向偏差触发与 fixture 规则晋级/回滚。 `python3 -m app.hub.experiment --help`。仅离线 fixture 参考实现，不调用真实平台、付费模型、发布、实际规则晋级或独立真实模型审计。真实上线需要单独接入与验收。
