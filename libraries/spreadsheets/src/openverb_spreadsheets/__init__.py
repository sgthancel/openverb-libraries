"""OpenVerb spreadsheet library and local XLSX adapter."""

from .manifest import load_manifest
from .xlsx import WorkbookSession

__all__ = ["WorkbookSession", "load_manifest"]
