# Changelog

All notable changes to `ai-media-ops` will be documented in this file.

## [0.0.6] - 2026-12-10

### 2026-12-12 补充
- 写稿成功时清空旧质检记录，拒绝用无效正文覆盖原稿。质检回写前再次核对输入，拦截迟到的旧稿结论和格式异常的模型结果。
- 五组验收核对证据引用、审核发现与闸门。新增 `invalid-audit` 离线场景，演示引用匹配但结论冲突时登记人工待审。
- 区分追踪文件与任务库，修正示例配置和演示提案中的审批提示，补充回归测试。

### Added
- 五个横向执行组，每组 1 个传输 Agent 和可配置的执行 Agent，保留三层结构。
- 为稿件与审核绑定版本和摘要，可修问题限次退回创意，重新制作、复审、验收；高风险、旧审核或超限上报人工。
- 用合成裸石样本跑通离线场景，保留原 Laya/Jev 故障切换和三工具配置；无真实接口或发布。

### Fixed
- 修正旧两组演示补证重写后，交接、质检和上交追踪仍标旧版本的问题。
- 缺失审核报告时登记人工待审，不误交接、不抛出空值异常；增加离线回归。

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
