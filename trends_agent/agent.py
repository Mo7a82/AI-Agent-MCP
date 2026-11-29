"""Google ADK agent that answers questions with live Google Trends data.

The agent does not call Google Trends itself. It starts the MCP server in
``trends_mcp`` as a child process over stdio and uses the tools it exposes.

Run with the ADK tooling from the repository root:

    adk web          # browser UI
    adk run trends_agent
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from google.adk.agents import LlmAgent
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from mcp import StdioServerParameters

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MODEL = os.getenv("TRENDS_AGENT_MODEL", "gemini-2.5-flash")

INSTRUCTION = """\
You are a market and search trends analyst. You answer questions using live
Google Trends data from your tools. Never invent numbers.

How to work:
- Pick the tool that fits the question. Use get_trending_now for "what is
  trending", get_interest_over_time for comparisons and history,
  get_interest_by_region for "where", and get_related_queries or
  get_related_topics for "what else are people searching".
- If a term is ambiguous, call get_keyword_suggestions first.
- Use ISO country codes for geo, for example SA for Saudi Arabia and AE for
  the United Arab Emirates. Default to worldwide when no place is given.
- Remember that interest values are relative (0 to 100) within the request,
  not absolute search volumes, and say so when it matters.
- If a tool returns an "error" field, explain it plainly. If it is a rate
  limit, suggest trying again shortly.

How to answer:
- Start with the direct answer, then the supporting figures.
- Use short bullet points or a small table for comparisons.
- State the timeframe and location the numbers cover.
"""

trends_toolset = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=sys.executable,
            args=["-m", "trends_mcp.server"],
            cwd=str(PROJECT_ROOT),
            env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
        ),
        timeout=60.0,
    ),
)

root_agent = LlmAgent(
    name="google_trends_agent",
    model=MODEL,
    description="Answers questions about what people search for, using live Google Trends data over MCP.",
    instruction=INSTRUCTION,
    tools=[trends_toolset],
)
