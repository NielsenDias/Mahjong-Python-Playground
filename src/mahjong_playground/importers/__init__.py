"""Importers for game records from other clients (#68)."""

from .mjlog import import_mjlog
from .tenhou6 import ImportError_, ImportResult, import_tenhou6

__all__ = ["ImportError_", "ImportResult", "import_mjlog", "import_tenhou6"]
