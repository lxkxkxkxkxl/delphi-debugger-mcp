"""Standalone MCP-layer scenario for the debugger tools.

Run as a subprocess by test_debugger_via_mcp_tools: in-process FastMCP
call_tool under pytest intermittently deadlocks (event loop never wakes
for a completed thread-pool future), while the same calls in a plain
process - like the real server - are reliable (verified 12/12 runs).
This script therefore exercises the exact production path: one
long-lived event loop, tools called through FastMCP.

Usage: mcp_scenario.py <exe_path> <project_dir>
Prints MCP_SCENARIO_OK and exits 0 on success.
"""

import asyncio
import json
import sys
from pathlib import Path

from delphi_mcp_server.server import DelphiMCPServer


async def call(server, name: str, args: dict) -> dict:
    content, _structured = await server.mcp.call_tool(name, args)
    return json.loads(content[0].text)


async def main() -> int:
    exe_path, project_dir = sys.argv[1], Path(sys.argv[2])
    server = DelphiMCPServer(
        log_file=project_dir / "mcp_scenario.log", project_dir=project_dir
    )
    try:
        launched = await call(server, "debug_launch", {"exe_path": exe_path})
        assert "error" not in launched, launched
        assert launched["state"] == "stopped", launched

        bp = await call(
            server, "debug_set_breakpoint", {"file": "LoopApp.dpr", "line": 11}
        )
        assert "error" not in bp, bp

        stop = await call(server, "debug_continue", {"timeout_seconds": 20})
        assert stop["reason"] == "breakpoint", stop
        assert stop["line"] == 11, stop

        evaluated = await call(server, "debug_eval", {"expression": "1+2*3"})
        assert evaluated["value"] == "0x7", evaluated

        regs = await call(server, "debug_registers", {})
        assert "eip" in regs, regs

        terminated = await call(server, "debug_terminate", {})
        assert terminated["state"] == "no_session", terminated
    except Exception:
        # Best effort: never leave the debuggee behind on failure.
        try:
            await call(server, "debug_terminate", {})
        except Exception:
            pass
        raise
    print("MCP_SCENARIO_OK", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
