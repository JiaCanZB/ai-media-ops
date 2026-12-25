"""向后兼容层：指向 app.tools.muse.MuseTool。"""
from app.tools.muse import MuseTool as MuseEngine

__all__ = ["MuseEngine"]
