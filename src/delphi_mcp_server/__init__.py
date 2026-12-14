"""Delphi MCP Server for Cursor IDE.

A Model Context Protocol (MCP) server that enables compilation of Delphi/Object Pascal 
projects within Cursor IDE, providing seamless integration with RAD Studio compilers.
"""

__version__ = "1.2.0"
__author__ = "Delphi MCP Team"
__email__ = "support@delphi-mcp.dev"

import os as _os

# The Cursor agent-host may launch the server with SystemRoot set to
# an empty string; importing asyncio then fails in _overlapped
# (WinError 10106). Restore it before the server module is imported.
if not _os.environ.get("SystemRoot"):
    _os.environ["SystemRoot"] = r"C:\Windows"

from .server import DelphiMCPServer
from .main import main

__all__ = ["DelphiMCPServer", "main"]
