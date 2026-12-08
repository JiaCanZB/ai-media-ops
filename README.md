# ai-media-ops（v0.0.4）

> 当前版本：`v0.0.4` ｜ 变更记录见 [CHANGELOG.md](./CHANGELOG.md) ｜ 配套框架文档：<https://github.com/JiaCanZB/ai-media-automation>

AI 自媒体运营系统的**可运行中枢**。

- **控制面中枢**（`app/hub/`）：借鉴 DeepSeek Super-Agent 架构（Router-Worker、快慢路径分流、线程上下文直通、计算与状态分离、Watchdog 自动恢复），负责调度、状态机、任务队列、健康检查、自愈、熔断、预算护栏与风险闸门。
- **中枢三套 AI 工具**（`app/tools/`）：**GrokBot**、**Muse** 与 **DeepSeek** 作为**三套平级的全栈 AI 工具**挂载在中枢核心位置上——**不是分工，各自均支持全流程各环节**，支持单选切换、互备降级与三工具对照赛马。

---

## 当前实现范围

| 状态 | v0.0.4 的范围 |
|---|---|
| 已实现 | 选题打分、脚本初稿、机器质检与人工审核闸门、复盘报告、规则迭代提案；中枢支持任务队列、重试、暂停与恢复。 |
| 人工执行 | 选题与内容终审、媒体制作与跨平台适配、平台后台发布、提供或录入真实运营数据；规则提案获人工批准后才生效。 |
| 规划中 | 自动采集、素材生成与剪辑编排、平台直连发布与指标自动回传。适配规则覆盖七个平台，不代表已接通七个平台。 |

质检闸门只判断内容能否进入人工打包和发布流程、是否还需复核。当前没有自动打包或发布入口。知识库的完整流程包含尚未接入的环节。

## 判断决策层：Laya / Jev（v0.0.4 设计补充）

**Laya 和 Jev 是同一层的两个平行后端，相互可替代，不是前后两道审核。** 两者回答事先定义的选择题、评分题和是非题，输出结构化结果，不负责写稿或执行操作。既有的 GrokBot / Muse / DeepSeek 三工具仍按原设计平行可替换；新增的是专用的判断层，不替换三工具。

| 后端 | 能力与使用方式 |
|---|---|
| **Laya** | 开源、可自托管的 System 1 决策模型。有多语种权重；可用 Python SDK 加载模型后调用 `predict(state, questions)`，或部署自己的 HTTP 服务。常用题型是 `choice`、`score`、`noul`；准备好本地权重和依赖后可在本地推理，适合需要保留在内部的素材。[项目与 Quickstart](https://github.com/NandhaKishorM/laya#quickstart) |
| **Jev** | TypeSafe AI 的托管 System One 模型。把业务状态与命名问题交给 API，取回类型化的选择、评分和是非判断及概率信息。可用 TypeSafe 的 `systemOne`，或带授权密钥调用 Vercel AI Gateway 的 `POST /v1/evaluate`（Gateway 用 `boolean` 表示是非题）。[TypeSafe 模型介绍](https://typesafe.ai/blog/introducing-system-one-models-and-jev) · [Gateway 接入指南](https://vercel.com/changelog/ai-gateway-now-supports-typesafe-clients-and-http-api-for-jev) |

### 工程接入约定（拟议，不是当前 CLI）

- **统一请求和结果。** 调用方只传最小业务状态、问题类型和限定选项；适配器统一返回 `value`、可选 `confidence`、`status`（`ok` / `uncertain` / `unavailable`）、实际后端与模型版本。概率与置信度不可直接跨模型比较：用同一批人工标注样本分别校准，保留各自缺失的字段，不伪造分数。
- **同一任务只需一个主后端。** 按环境选择 Laya 或 Jev。超时、服务不可用或响应无效时，只在数据允许且备用可用的前提下切一次；两边都不可用则回到现有规则或人工队列。低置信、拒答或规则冲突直接转人工，不通过换模型争取放行。
- **先接一个小场景。** 例如把「脚本摘录、分发平台、已有质检信号」交给判断层，在「继续质检、缺证据退回、人审」里选一个。由代码校验返回值并执行路由；硬规则、人工终审和发布权限不变。发往托管服务的字段先脱敏，不传密钥、订单联系信息或未获授权的素材。
- **上线前只记录建议。** 对同一组标注样本比较误放率、人工复核率、延迟与成本；记录实际后端、版本、耗时与是否切换，不把原始敏感输入写进常规日志。

**交付状态：本节只记录 v0.0.4 的设计。两种后端都尚未接入运行时代码，也没有加入现有 `--tool`、Mock 演示或依赖清单。**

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

## 中枢架构（v0.0.4：Super-Agent 控制面 + 三套平级 AI 工具底座）

```
                    ┌──────────────────────────────────────┐
                    │   Router / 调度器 (cli / scheduler)   │
                    │   快慢路径分流 · 线程直通 (note)      │
                    └──────────────────┬───────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  中枢控制面 (app/hub/)                                                   │
│  state（状态机）· tasks（幂等队列+线程直通）· gates（风险闸门）          │
│  heal（熔断/预算）· health（Watchdog僵死恢复）· runner（Worker隔离分发） │
└──────────────────────────────────────┬───────────────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  中枢三工具路由 (app/tools/hub_router.py + traces 执行追踪)              │
│  支持：主工具切换 (--tool) / 熔断互备降级 / 多工具对照赛马 (compare)     │
│                                                                          │
│   ┌──────────────┐   平级全栈   ┌──────────────┐   平级全栈   ┌──────────────┐
│   │   GrokBot    │ ◄═════════► │     Muse     │ ◄═════════► │   DeepSeek   │
│   │ (grokbot.py) │   互备/赛马  │  (muse.py)   │   互备/赛马  │(deepseek.py) │
│   └──────────────┘             └──────────────┘             └──────────────┘
│                   └────────────────► Mock (mock.py) ◄────────────────┘   │
└──────────────────────────────────────┬───────────────────────────────────┘
                                       ▼
        业务环节 Workers (app/agents/)：scorer · writer · qc · analyst · learner
```

### 控制面模块

| 模块 | 文件 | 作用 |
|---|---|---|
| 状态机 | `app/hub/state.py` | 任务状态与合法流转，非法流转直接拒绝 |
| 任务队列 | `app/hub/tasks.py` | 幂等键、领取、流转、重试退避、死信 |
| 自愈 | `app/hub/heal.py` | 熔断器、预算护栏、自动降级、异常自动暂停 |
| 健康检查 | `app/hub/health.py` | 队列积压、失败率、预算、熔断、暂停状态 |
| 风险闸门 | `app/hub/gates.py` | 低风险自动打包 / 中风险抽检 / 高风险强制人工 |
| 执行器 | `app/hub/runner.py` | 队列领取、环节分发与失败重试推进 |
| 调度 | `app/hub/scheduler.py` | 定时任务、全局暂停、异常捕获与告警 |

### 中枢三套 AI 工具（非分工，平级全能）

| 工具 | 文件 | 定位与能力 |
|---|---|---|
| **GrokBot** | `app/tools/grokbot.py` | 第一套中枢全栈 AI 工具：覆盖 `score` / `write` / `qc` / `report` / `learn` 全部环节 |
| **Muse** | `app/tools/muse.py` | 第二套中枢全栈 AI 工具：与 GrokBot 平级，同样覆盖 `score` / `write` / `qc` / `report` / `learn` 全部环节 |
| **DeepSeek** | `app/tools/deepseek.py` | 第三套中枢全栈 AI 工具：与 GrokBot/Muse 平级，支持前缀缓存统计（`cache_hit_tokens`）与可选 Thinking 推理模式 |
| Mock | `app/tools/mock.py` | 离线确定性工具：保证无密钥也能完整跑通与最终兜底 |
| 工具路由 | `app/tools/hub_router.py` | 负责单选切换、预算/熔断时平级互备降级、`compare` 多工具赛马及 `traces` 全链路追踪 |

> 注：所有规则与提示词迭代（`learn` 环节）无论由 GrokBot、Muse 还是 DeepSeek 产出，都永远只是**提案**，必须人工批准后才写入正式规则（`learnings` 表 + `data/exports/proposals.md`）。原 `app/engines/` 目录保留为向后兼容转发层。

---

## 接入真实工具（GrokBot / Muse / DeepSeek）

复制 `.env.example` 为 `.env` 后按需填写一套或多套工具：

```bash
OPS_TOOL=deepseek          # mock | grokbot | muse | deepseek（主驱动工具）
OPS_FALLBACK_TOOL=grokbot  # 主工具超预算或熔断时自动切到的备用工具

# 工具 1：GrokBot
GROKBOT_BASE_URL=https://api.x.ai/v1
GROKBOT_API_KEY=
GROKBOT_MODEL=
GROKBOT_PRICE_IN_PER_1K=0
GROKBOT_PRICE_OUT_PER_1K=0

# 工具 2：Muse（OpenMuse / MUSE 等兼容接口）
MUSE_BASE_URL=
MUSE_API_KEY=
MUSE_MODEL=
MUSE_PRICE_IN_PER_1K=0
MUSE_PRICE_OUT_PER_1K=0

# 工具 3：DeepSeek（支持自动前缀缓存与推理模式）
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_API_KEY=
DEEPSEEK_MODEL=
DEEPSEEK_PRICE_IN_PER_1K=0
DEEPSEEK_PRICE_CACHE_HIT_PER_1K=0
DEEPSEEK_PRICE_OUT_PER_1K=0
DEEPSEEK_THINKING=0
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
2. **打包和发布由人完成**：中枢给出质检结论和闸门决定，不代替人打包或点发布。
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
│   ├── tools/     base.py mock.py grokbot.py muse.py deepseek.py hub_router.py
│   ├── engines/   （向后兼容转发至 app/tools/）
│   ├── agents/    scorer.py writer.py qc.py analyst.py learner.py
│   ├── prompts/   writer_v1.md scorer_v1.md qc_v1.md learner_v1.md
│   └── rules/     scoring_weights.json bans.json platforms.json
├── data/          ops.db  exports/  assets/
├── tests/         test_smoke.py
├── VERSION  CHANGELOG.md  .env.example  .gitignore  requirements.txt
└── README.md
```
