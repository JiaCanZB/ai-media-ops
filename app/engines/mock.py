"""向后兼容层：指向 app.tools.mock.MockTool。"""
from app.tools.mock import MockTool as MockEngine

__all__ = ["MockEngine"]
