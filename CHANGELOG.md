# Changelog

All notable changes to `ai-media-ops` will be documented in this file.

## [0.0.2] - 2026-12-07

### Changed
- **中枢三 AI 工具平级架构（核心升级）**：
  - 废除旧版「Grok 管生成、Muse 管进化」的分工模式，将 **GrokBot**、**Muse** 与 **DeepSeek** 定位为平级挂载在中枢核心位置上的**三套全栈 AI 工具**。
  - 新增 `app/tools/`（`base.py`、`grokbot.py`、`muse.py`、`deepseek.py`、`mock.py`、`hub_router.py`），三套工具均完整覆盖 `score`、`write`、`qc`、`report`、`learn` 全流程环节。
  - 原 `app/engines/` 保留为向后兼容转发层；`app/agents/`（含 `learner.py`）取消对单一工具的写死绑定，统一接受 `--tool` 指定或中枢路由。
- **融入 DeepSeek Super-Agent 设计框架**：
  - 新增 `traces` 表与 `hub_router` 全链路执行追踪（含 `path_type` 快慢路径、`latency_ms`、`cache_hit_tokens` 前缀缓存命中与推理链回传辅助函数 `append_reasoning_turn`）。
  - 新增 `thread_notes` 表与 `tasks.append_thread_note` / `cli note` 线程上下文直通能力，人工补充指令自动注入 Worker 上下文。
  - 新增 `tasks.recover_stalled` Watchdog 巡检，集成于 `health.guard()` 自动恢复超时卡死的 `running` 任务。
- **配置与 CLI 升级**：
  - `app/config.py` 与 `.env.example` 升级为 `OPS_TOOL` / `OPS_FALLBACK_TOOL` 与 `GROKBOT_*` / `MUSE_*` / `DEEPSEEK_*`（向下兼容旧 `OPS_ENGINE` 与 `GROK_*` 环境变量）。
  - `app/cli.py` 为各业务命令增加 `--tool` 开关，并新增 `tools`、`traces`、`note` 与三工具 `compare` 对照赛马命令。

### Added
- `VERSION`（`0.0.2`）与 `CHANGELOG.md`。
- 双工具路由链互备降级与双工具对照赛马单元测试。

## [0.0.1] - 2026-12-07

### Added
- 初始化中枢控制面（`state`、`tasks`、`heal`、`health`、`gates`、`runner`、`scheduler`）、规则与版本化提示词、五个核心 Agent 及零依赖单元测试。
