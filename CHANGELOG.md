## 未发布

- 新增 `python3 -m app.cli trend` 离线周环比诊断。分平台、观察窗口和来源去重，将涨粉变化拆为曝光与涨粉效率两项，计算汇总点击率百分点差。样本不足、缺报或同一时点有冲突时给出补证建议。保持现有周报和跨仓接口兼容。

# v0.0.11 · 候选（未部署）

- 新增仅模拟的发布回执、对账、时间留出校准、同向偏差触发与 fixture 规则晋级/回滚。
- 已有 v0.0.10 选题交接兼容；真实模型与平台授权未上线。

# Changelog

All notable changes to `ai-media-ops` will be documented in this file.

## [0.0.10] - 2026-12-19

- 付费模型请求先按输入、输出上限及配置费率在同一 SQLite 库原子预留 UTC 日预算。预算为零或不足走备用路由或 Mock；没有确认用量时，预留额度不当作实付、当天不复用。
- 响应内容无效也先读取返回的用量，按实际可确认的用量统计；错误追踪不写原回复或推理内容。
- 取消常规运行日志的外部 Webhook 推送。异常自动回退、补证或隔离；确认且必须立即介入的事故只登记本地紧急任务，本版未接外部告警服务。
- 对齐采集仓 v0.0.10 的双 Markdown 交接与同源证据保护。复测六平台单项目、旧版双平台及定向目标；不调用真实模型、平台 API 或发布。

### 选题闭环补充（2026-12-20）

- 可选接收选题 Markdown，按项目、采集修订、快照与交接摘要、选题卡、雷达图及已核对的主号证据绑定到下一期创作 Brief；未就绪时只回传分析和待补证。无选题交接参数时原入口不变，默认不发布。

## [0.0.9] - 2026-12-16

- 可选 DeepSeek 1214 配置使用官方 `deepseek-flash` 别名，明确推理开关、输出控制与费率；默认无远程调用。保留三工具互备与 Laya/Jev 判断层。
- 下游对涨粉目标按平台、项目账号代号、窗口和流量口径匹配；非唯一/缺失/隔离证据只反馈，不借用其它账号或指标，不自动发布。
- 离线测试覆盖带费率的模拟 HTTP、JSON 拒收及多账号目标场景，未调用付费服务。

## [0.0.7] - 2026-12-13

### 版本登记
- 与本次成套交付统一登记为 v0.0.7。多平台数据采集、分析和反馈功能由独立项目交付，本仓未新增该模块，也未变更现有工作流。

### 数据交接补充
- 接收独立数据仓的 Markdown 快照与回执，核验项目、修订和摘要，落盘分析、反馈和有证据的创意 Brief；不自动发布。
- 增加可复跑的跨仓单项目验收。从合成双路采集到最终创作草稿，逐份回读 6 个 Markdown 文件并核验 SHA-256 引用。

## [0.0.6] - 2026-12-10

### Super-Agent 裁决（2026-12-12）
- 人工参与限于下达任务、接收结果和紧急干预。五组与两组演示将常规异常交最高层处理。新增 `emergency` 演练，保留人工发布权限。
- 工作流完成状态从 `awaiting_manual_packaging` 改为 `ready_for_acceptance`。无法解决的普通异常记为 `super_blocked`。只有紧急事件使用 `awaiting_human`。
- 普通质检以 `gate.can_deliver` 判断交付资格。旧调用方需更新判断条件，不能根据 `require_human=false` 推断已经通过。

### 五组工作流与复检
- 三层五组分别负责数据、创意、生产、审核与验收。每组有一个传输 Agent 和可配置的执行 Agent，沿用 Laya/Jev 离线判断与三套工具配置。
- 用合成裸石样本验证版本和摘要绑定、限次返工与重新验收。缺单补审、错版取回匹配报告、结论矛盾重做，证据不足时不交付。
- 普通写稿成功后清空旧质检结论，拒绝无效正文和迟到的旧稿结果。两组演示在补证重写后使用正确修订号。
- 区分追踪文件和任务库，补充回归验证与提案审批提示。

## [0.0.5] - 2026-12-09

### Added
- 补充 Laya/Jev 离线判断：主备可以互换，超时或返回无效时只切换一次；低置信、明确要求人审或两边失败时记录人工待审任务。保留证据检查和质检闸门，不接真实模型。
- 新增 `project-demo`：Super-Agent、组间传输 Agent 与本组基础 Agent，复用现有队列、执行器、状态机和 Mock。
- 离线验证正常交接、缺证升级与回派、高风险人工闸门，导出每次独立的项目追踪；不接入新模型或自动发布。

## [0.0.4] - 2026-12-08

### Documentation
- 明确 `demo` 的远程调用和费用边界，提供无密钥 Mock 快速上手及独立的工作库、单测入口。
- 区分已实现、人工执行和规划中功能，明确发布包仍需人工发布；不修改运行逻辑。
- 补充 Laya 与 Jev 平行、可替换的结构化判断层及适用场景、接入与降级边界；仅文档，不改变现有三工具或运行逻辑。

### Fixed
- 每次 Mock 演示使用独立数据库和导出，避免重跑污染指标或跳过队列任务。
- 周报按 UTC ISO 周筛选指标、内容和成本并显示范围；CLI 支持 `report --week`。
- 补齐测试库 `seed` 指引；质检通过明确提示待人工打包与发布。

## [0.0.3] - 2026-12-07

### Added & Changed
- **DeepSeek 加入中枢平级三工具矩阵**：
  - 新增 `app/tools/deepseek.py`（`DeepSeekTool`）与 `app/engines/deepseek.py` 兼容层，与 `GrokBot`、`Muse` 平级挂载在中枢核心位置，各自完整覆盖 `score`、`write`、`qc`、`report`、`analyze`、`learn` 全流程环节。
  - `app/config.py` 与 `.env.example` 新增 `DEEPSEEK_*`、`DEEPSEEK_THINKING` 与 `TASK_TIMEOUT_SEC` 配置；`app/cli.py` 支持 `--tool deepseek` 及三工具 `compare` 对照赛马。
- **融入 DeepSeek Super-Agent 设计架构**：
  - 新增 `traces` 表与 `hub_router` 全链路执行追踪（含 `path_type` 快慢路径、`latency_ms`、`cache_hit_tokens` 前缀缓存命中统计与推理链回传辅助函数 `append_reasoning_turn`），新增 `cli traces`。
  - 新增 `thread_notes` 表与 `tasks.append_thread_note` / `cli note` 线程上下文直通能力，人工补充指令自动注入 Worker 上下文。
  - 新增 `tasks.recover_stalled` Watchdog 巡检，集成于 `health.guard()` 自动恢复超时卡死的 `running` 任务。
  - 新增三工具平级路由、Super-Agent Watchdog 与线程直通单元测试。
- **7 平台扩展与双语质检增强**：
  - `app/rules/platforms.json` 补齐 `x`、`tiktok`、`facebook`（含 `format`、`language`、`max_script_chars`、`max_title_chars`）。
  - `app/tools/mock.py` 与 `app/prompts/writer_v1.md` 支持按 `video` / `image_text` / `post` 与中/英文分模板生成（`x` 严格 `≤ 280` 字符）。
  - `app/rules/bans.json`、`app/agents/qc.py` 与 `MockTool._qc` 补全英文禁词/高风险词、英文 CTA 识别及标题字数校验。

## [0.0.2] - 2026-12-07

### Changed
- **中枢双 AI 工具重定位**：
  - 废除旧版「Grok 管生成、Muse 管进化」的分工模式，将 **GrokBot** 与 **Muse** 定位为平级挂载在中枢核心位置上的两套全栈 AI 工具。
  - 新增 `app/tools/`（`base.py`、`grokbot.py`、`muse.py`、`mock.py`、`hub_router.py`），原 `app/engines/` 保留为向后兼容转发层；取消 `learner.py` 等 Agent 对单一工具的绑定。
  - 配置升级为 `OPS_TOOL` / `OPS_FALLBACK_TOOL` 与 `GROKBOT_*` / `MUSE_*`，CLI 新增 `--tool`、`tools` 与 `compare`。

### Added
- `VERSION`（`0.0.2`）与 `CHANGELOG.md`。

## [0.0.1] - 2026-12-07

### Added
- 初始化中枢控制面（`state`、`tasks`、`heal`、`health`、`gates`、`runner`、`scheduler`）、规则与版本化提示词、五个核心 Agent 及零依赖单元测试。
