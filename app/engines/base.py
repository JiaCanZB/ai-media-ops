"""向后兼容层：v0.0.2 起引擎统一收敛至 app/tools（v0.0.3 已升级为 GrokBot / Muse / DeepSeek 平级三工具）。"""
from app.tools.base import BaseHubTool as BaseEngine
from app.tools.base import ToolResult as EngineResult
from app.tools.base import extract_json

__all__ = ["BaseEngine", "EngineResult", "extract_json"]
