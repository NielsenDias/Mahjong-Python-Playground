"""Importers for game records from other clients (#68)."""

from .majsoul import import_majsoul
from .mjlog import import_mjlog
from .tenhou6 import ImportError_, ImportResult, import_tenhou6

__all__ = ["ImportError_", "ImportResult", "import_majsoul", "import_mjlog", "import_tenhou6"]
