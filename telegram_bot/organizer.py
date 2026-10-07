"""Backward compatibility shim delegating to app.services.artifacts."""
from app.services.artifacts import organize_research_task, update_catalog

__all__ = ["organize_research_task", "update_catalog"]
