"""向后兼容层：指向 app.tools.deepseek.DeepSeekTool。"""
from app.tools.deepseek import DeepSeekTool as DeepSeekEngine

__all__ = ["DeepSeekEngine"]
