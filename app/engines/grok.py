"""向后兼容层：指向 app.tools.grokbot.GrokBotTool。"""
from app.tools.grokbot import GrokBotTool as GrokEngine

__all__ = ["GrokEngine"]
