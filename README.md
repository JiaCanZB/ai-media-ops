# ai-media-ops（v0.0.2）

> 当前版本：`v0.0.2` ｜ 变更记录见 [CHANGELOG.md](./CHANGELOG.md) ｜ 配套框架文档：<https://github.com/JiaCanZB/ai-media-automation>

AI 自媒体运营系统的**可运行中枢**。

- **控制面中枢**（`app/hub/`）：借鉴 DeepSeek Super-Agent 架构（Router-Worker、快慢路径分流、线程上下文直通、计算与状态分离、Watchdog 自动恢复），负责调度、状态机、任务队列、健康检查、自愈、熔断、预算护栏与风险闸门。
- **中枢三套 AI 工具**（`app/tools/`）：**GrokBot**、**Muse** 与 **DeepSeek** 作为**三套平级的全栈 AI 工具**挂载在中枢核心位置上——**不是分工，各自均支持全流程各环节**，支持单选切换、互备降级与三工具对照赛马。

---

## 30 秒跑起来（零依赖）

```bash
cd ai-media-ops
python3 -m app.cli init      # 建库
python3 -m app.cli demo      # 离线端到端跑一遍全流程（Mock 兜底，无需任何密钥）
python3 -m app.cli tools     # 查看中枢三套工具（GrokBot / Muse / DeepSeek / Mock）状态
python3 -m app.cli traces    # 查看 Super-Agent 执行追踪（含延迟与缓存命中）
python3 -m app.cli health    # 看中枢健康报告
python3 -m unittest discover -s tests -v
```

只依赖 Python 3.10+ 标准库。接入真实远程 AI 工具（`httpx`）时再装：`pip install -r requirements.txt`。

---

## 中枢架构（v0.0.2：Super-Agent 控制面 + 三套平级 AI 工具底座）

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
python3 -m app.cli init                                  # 初始化数据库
python3 -m app.cli demo                                  # 离线端到端演示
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

## 安全底线（写死在代码里）

1. **高风险内容永不自动发布**（`gates.py` 常量，不靠人记）。
2. **发布默认人工**：中枢只产出「发布包」，不代替人点发布。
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
