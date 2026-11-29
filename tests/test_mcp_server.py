"""End-to-end test of the MCP server over a real stdio connection.

The server is started as a subprocess, the same way the ADK agent starts it.
Only tool discovery and input validation are checked, so no network is needed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_TOOLS = {
    "get_interest_over_time",
    "get_interest_by_region",
    "get_related_queries",
    "get_related_topics",
    "get_keyword_suggestions",
    "get_trending_now",
}


async def _session_call(fn):
    params = StdioServerParameters(command=sys.executable, args=["-m", "trends_mcp.server"], cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            return await fn(session)


def test_server_lists_all_tools():
    async def check(session):
        return await session.list_tools()

    result = anyio.run(_session_call, check)
    names = {t.name for t in result.tools}
    assert names == EXPECTED_TOOLS
    for tool in result.tools:
        assert tool.description
        assert tool.annotations and tool.annotations.read_only_hint


def test_invalid_keyword_returns_error_payload():
    async def check(session):
        return await session.call_tool("get_related_queries", {"keyword": "   "})

    result = anyio.run(_session_call, check)
    payload = result.structured_content or json.loads(result.content[0].text)
    payload = payload.get("result", payload)
    assert "error" in payload


@pytest.mark.skipif("not config.getoption('--live')")
def test_live_trending_now():
    async def check(session):
        return await session.call_tool("get_trending_now", {"geo": "US", "limit": 3})

    result = anyio.run(_session_call, check)
    payload = result.structured_content or json.loads(result.content[0].text)
    payload = payload.get("result", payload)
    assert "error" not in payload, payload
    assert payload["count"] > 0
