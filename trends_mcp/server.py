"""Google Trends MCP server (stdio transport).

Run it directly:

    python -m trends_mcp.server

Any MCP client that speaks stdio (Google ADK, Claude Desktop, MCP Inspector)
can launch this process and call its tools.
"""

from __future__ import annotations

import logging
import sys
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from trends_mcp import __version__
from trends_mcp.trends_client import GoogleTrendsClient, TrendsError

# stdout carries the JSON-RPC stream, so logs must go to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

INSTRUCTIONS = """\
Live Google Trends data. Search interest values are relative (0 to 100) inside
the requested keyword set, timeframe and location, so they are not absolute
search volumes. Compare at most five keywords per call.

Timeframe examples: "now 1-H", "now 7-d", "today 1-m", "today 3-m",
"today 12-m", "today 5-y", "all", or "2025-01-01 2025-06-30".
Geo is an ISO country code such as "SA", "AE", "US" or a sub-region such as
"US-CA". Leave it empty for worldwide.
"""

mcp = MCPServer(name="google-trends", version=__version__, instructions=INSTRUCTIONS)
client = GoogleTrendsClient()

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True, idempotent_hint=True)

Keywords = Annotated[list[str], Field(description="One to five search terms to compare.", min_length=1, max_length=5)]
Keyword = Annotated[str, Field(description="A single search term.")]
Timeframe = Annotated[str, Field(description='Time window, for example "today 12-m" or "now 7-d".')]
Geo = Annotated[str, Field(description='ISO country or region code such as "SA" or "US-NY". Empty means worldwide.')]


def _run(fn, *args, **kwargs) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except TrendsError as exc:
        # Returned as data so the model can read the reason and adjust.
        return {"error": str(exc)}


@mcp.tool(annotations=READ_ONLY)
def get_interest_over_time(
    keywords: Keywords,
    timeframe: Timeframe = "today 12-m",
    geo: Geo = "",
    category: Annotated[int, Field(description="Google Trends category id. 0 means all categories.")] = 0,
    gprop: Annotated[str, Field(description='Search property: "", "news", "images", "youtube" or "froogle".')] = "",
) -> dict[str, Any]:
    """Return relative search interest over time for up to five keywords, with a per-keyword summary."""
    return _run(client.interest_over_time, keywords, timeframe=timeframe, geo=geo, category=category, gprop=gprop)


@mcp.tool(annotations=READ_ONLY)
def get_interest_by_region(
    keywords: Keywords,
    timeframe: Timeframe = "today 12-m",
    geo: Geo = "",
    resolution: Annotated[str, Field(description='"COUNTRY", "REGION", "CITY" or "DMA".')] = "COUNTRY",
    include_low_volume: bool = False,
    limit: Annotated[int, Field(ge=1, le=250)] = 25,
) -> dict[str, Any]:
    """Return where the keywords are searched most, ranked by the first keyword."""
    return _run(
        client.interest_by_region,
        keywords,
        timeframe=timeframe,
        geo=geo,
        resolution=resolution,
        include_low_volume=include_low_volume,
        limit=limit,
    )


@mcp.tool(annotations=READ_ONLY)
def get_related_queries(
    keyword: Keyword,
    timeframe: Timeframe = "today 12-m",
    geo: Geo = "",
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> dict[str, Any]:
    """Return the top and rising search queries related to a keyword."""
    return _run(client.related_queries, keyword, timeframe=timeframe, geo=geo, limit=limit)


@mcp.tool(annotations=READ_ONLY)
def get_related_topics(
    keyword: Keyword,
    timeframe: Timeframe = "today 12-m",
    geo: Geo = "",
    limit: Annotated[int, Field(ge=1, le=50)] = 10,
) -> dict[str, Any]:
    """Return the top and rising topics (entities) related to a keyword."""
    return _run(client.related_topics, keyword, timeframe=timeframe, geo=geo, limit=limit)


@mcp.tool(annotations=READ_ONLY)
def get_keyword_suggestions(keyword: Keyword) -> dict[str, Any]:
    """Return Google Trends entity suggestions for a keyword, useful to disambiguate a term."""
    return _run(client.suggestions, keyword)


@mcp.tool(annotations=READ_ONLY)
def get_trending_now(
    geo: Annotated[str, Field(description='ISO country code such as "SA", "US" or "GB".')] = "US",
    limit: Annotated[int, Field(ge=1, le=50)] = 20,
) -> dict[str, Any]:
    """Return the searches trending right now in a country, with approximate traffic and news links."""
    return _run(client.trending_now, geo=geo, limit=limit)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
