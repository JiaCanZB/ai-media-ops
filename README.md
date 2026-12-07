# ai-media-ops

AI 自媒体运营系统的**可运行中枢**。配套框架文档：<https://github.com/JiaCanZB/ai-media-automation>

中枢的职责只有一句话：**让整套系统持续正常运转**——调度、状态机、健康检查、自愈、熔断、预算护栏、风险闸门、一键暂停与恢复。

---

## 30 秒跑起来（零依赖）

```bash
cd ai-media-ops
python3 -m app.cli init      # 建库
python3 -m app.cli demo      # 离线端到端跑一遍全流程（Mock 引擎，无需任何密钥）
python3 -m app.cli health    # 看中枢健康报告
python3 -m unittest discover -s tests -v
```

只依赖 Python 3.10+ 标准库。真实引擎（httpx）用到时再装：`pip install -r requirements.txt`。

---

## 中枢包含什么

| 模块 | 文件 | 作用 |
|---|---|---|
| 状态机 | `app/hub/state.py` | 任务状态与合法流转，非法流转直接拒绝 |
| 任务队列 | `app/hub/tasks.py` | 幂等键、领取、流转、重试退避、死信 |
| 自愈 | `app/hub/heal.py` | 熔断器、预算护栏、自动降级、异常自动暂停 |
| 健康检查 | `app/hub/health.py` | 队列积压、失败率、预算、熔断、暂停状态 |
| 风险闸门 | `app/hub/gates.py` | 低风险自动 / 中风险抽检 / 高风险强制人工 |
| 调度 | `app/hub/scheduler.py` | 定时任务、全局暂停、异常捕获与告警 |
| 引擎路由 | `app/engines/router.py` | 按环节选引擎，预算与熔断不过就降级 |

## 两套 AI 引擎

| 引擎 | 文件 | 定位 |
|---|---|---|
| **Grok** | `app/engines/grok.py` | 生成与判断侧：选题打分、脚本、质检、复盘 |
| **Muse** | `app/engines/muse.py` | 记忆与自进化侧：经验沉淀、规则与提示词迭代提案 |
| Mock | `app/engines/mock.py` | 离线确定性引擎，保证无密钥也能完整跑通 |

分工原则：**Grok 负责「这一次写得好不好」，Muse 负责「下一次比这一次好」。**
Muse 的产出永远是**提案**，必须人工批准后才写入规则（`learnings` 表 + `data/exports/proposals.md`）。

---

## 接入真实引擎

复制 `.env.example` 为 `.env` 后填写：

```bash
OPS_ENGINE=grok            # mock | grok | muse
OPS_FALLBACK_ENGINE=mock   # 预算超限或熔断时降级到谁

# Grok（xAI，OpenAI 兼容接口；模型名与价格以官方文档为准）
GROK_BASE_URL=https://api.x.ai/v1
GROK_API_KEY=
GROK_MODEL=
GROK_PRICE_IN_PER_1K=0
GROK_PRICE_OUT_PER_1K=0

# Muse（留空则使用本地模式：复用 Grok/Mock 做经验提炼）
MUSE_BASE_URL=
MUSE_API_KEY=
MUSE_MODEL=

NOTIFY_WEBHOOK=            # 飞书/企业微信机器人
DAILY_BUDGET_CNY=20
```

外部 Muse 服务（OpenMuse / MUSE 等开源实现的接口形态各不相同）：本仓提供 `MuseEngine.call_external()` 适配位，**接口路径与字段需按你实际选用的项目文档对齐后再启用**；默认走本地模式，不依赖任何外部服务。

---

## 常用命令

```bash
python3 -m app.cli init                       # 初始化数据库
python3 -m app.cli demo                       # 离线端到端演示
python3 -m app.cli score   --topic T-xxx      # 选题打分
python3 -m app.cli write   --content C-xxx    # 生成脚本
python3 -m app.cli qc      --content C-xxx    # 质检 + 风险闸门
python3 -m app.cli report                     # 生成周复盘报告
python3 -m app.cli learn                      # Muse 经验沉淀（产出提案）
python3 -m app.cli health                     # 健康报告
python3 -m app.cli pause                      # 一键暂停全部自动任务
python3 -m app.cli resume                     # 恢复
python3 -m app.cli run                        # 启动调度循环（Ctrl+C 退出）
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
│   ├── hub/       state.py tasks.py heal.py health.py gates.py scheduler.py
│   ├── engines/   base.py mock.py grok.py muse.py router.py
│   ├── agents/    scorer.py writer.py qc.py analyst.py learner.py
│   ├── prompts/   writer_v1.md scorer_v1.md qc_v1.md learner_v1.md
│   └── rules/     scoring_weights.json bans.json platforms.json
├── data/          ops.db  exports/  assets/
├── tests/         test_smoke.py
├── .env.example  .gitignore  requirements.txt
└── README.md
```
