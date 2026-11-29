# AI Agent with MCP: live Google Trends

A Google ADK agent that answers questions about search behavior using live Google Trends data. The data comes from a Python MCP server that the agent starts and talks to over stdio.

You can ask things like:

- What is trending in Saudi Arabia right now?
- Compare interest in "n8n", "Zapier" and "Make.com" over the last 12 months.
- Where in the world is "open banking" searched the most?
- What rising queries are related to "RAG"?

The agent picks the right tool, calls the MCP server, and explains the numbers.

## Technology stack

| Layer | Technology |
|---|---|
| Language | Python 3.10 or later (tested on 3.11 and 3.13) |
| Agent framework | [Google Agent Development Kit (ADK)](https://google.github.io/adk-docs/) 2.x, `LlmAgent` with `McpToolset` |
| LLM | Gemini (default `gemini-2.5-flash`, configurable) through AI Studio or Vertex AI |
| Tool protocol | [Model Context Protocol](https://modelcontextprotocol.io/) Python SDK 2.x, `MCPServer` |
| Transport | stdio (the agent launches the server as a child process) |
| Data source | Google Trends through [pytrends](https://github.com/GeneralMills/pytrends), plus the public Google Trends "Trending now" RSS feed |
| Tests | pytest, with a real stdio round trip against the server |

## How it works

```
 +-------------+      prompt       +---------------------------+
 |    User     | ----------------> |  Google ADK LlmAgent      |
 | (adk web,   | <---------------- |  google_trends_agent      |
 |  CLI)       |      answer       |  model: Gemini            |
 +-------------+                   +-------------+-------------+
                                                 |  McpToolset
                                                 |  JSON-RPC over stdio
                                                 v
                                   +---------------------------+
                                   |  MCP server               |
                                   |  python -m trends_mcp.server
                                   |  6 read-only tools        |
                                   +-------------+-------------+
                                                 |  HTTPS
                                                 v
                                   +---------------------------+
                                   |  Google Trends            |
                                   |  explore API (pytrends)   |
                                   |  trending/rss feed        |
                                   +---------------------------+
```

1. You send a question to the ADK agent through `adk web`, `adk run` or `run_agent.py`.
2. On first use, `McpToolset` starts `python -m trends_mcp.server` as a subprocess and asks it for its tool list over stdio.
3. Gemini reads the tool schemas and decides which tool to call and with which arguments.
4. The MCP server calls Google Trends, converts the pandas results into plain JSON, and sends them back.
5. The agent turns the JSON into an answer, with the timeframe and location the numbers cover.

The MCP server has no dependency on ADK. Any MCP client that supports stdio, such as Claude Desktop or the MCP Inspector, can use it directly.

## Project structure

```
AI-Agent-MCP/
├── trends_mcp/                 MCP server package
│   ├── __init__.py
│   ├── server.py               MCPServer, tool definitions, stdio entry point
│   └── trends_client.py        Google Trends wrapper (pytrends + RSS), retries, JSON shaping
├── trends_agent/               Google ADK agent package (discovered by `adk web`)
│   ├── __init__.py
│   ├── agent.py                root_agent with McpToolset over stdio
│   └── .env.example
├── tests/
│   ├── conftest.py             adds the --live flag
│   ├── test_trends_client.py   unit tests with mocked Google responses
│   └── test_mcp_server.py      stdio integration tests against the real server
├── run_agent.py                command line runner (single question or chat)
├── .github/workflows/tests.yml CI on push and pull request
├── .env.example
├── pyproject.toml
├── requirements.txt
└── requirements-dev.txt
```

## MCP tools

All tools are read-only and annotated with `readOnlyHint`, `idempotentHint` and `openWorldHint`.

| Tool | What it returns | Main arguments |
|---|---|---|
| `get_interest_over_time` | Relative interest (0 to 100) per date for up to five keywords, plus mean, max, peak date and latest value per keyword | `keywords`, `timeframe`, `geo`, `category`, `gprop` |
| `get_interest_by_region` | Countries, regions, cities or metros ranked by interest in the first keyword | `keywords`, `timeframe`, `geo`, `resolution`, `include_low_volume`, `limit` |
| `get_related_queries` | Top and rising queries related to one keyword | `keyword`, `timeframe`, `geo`, `limit` |
| `get_related_topics` | Top and rising topics (Knowledge Graph entities) related to one keyword | `keyword`, `timeframe`, `geo`, `limit` |
| `get_keyword_suggestions` | Entity suggestions, useful when a term is ambiguous (for example "python" the language or the snake) | `keyword` |
| `get_trending_now` | Searches trending right now in a country, with approximate traffic and up to three news links each | `geo`, `limit` |

Argument formats:

- `timeframe` accepts `now 1-H`, `now 4-H`, `now 1-d`, `now 7-d`, `today 1-m`, `today 3-m`, `today 12-m`, `today 5-y`, `all`, or an explicit range such as `2025-01-01 2025-06-30`.
- `geo` is an ISO 3166 country code (`SA`, `AE`, `US`) or a sub-region (`US-CA`). Leave it empty for worldwide.
- `gprop` narrows the search property to `news`, `images`, `youtube` or `froogle` (Google Shopping). Empty means web search.
- `resolution` is one of `COUNTRY`, `REGION`, `CITY` or `DMA`.

Example response from `get_interest_over_time` (trimmed):

```json
{
  "keywords": ["n8n", "zapier"],
  "timeframe": "today 3-m",
  "geo": "SA",
  "note": "Values are relative search interest from 0 to 100, where 100 is the peak in this window.",
  "summary": {
    "n8n":    {"mean": 61.4, "max": 100, "peak_date": "2026-11-15T00:00:00", "latest": 88},
    "zapier": {"mean": 22.7, "max": 35,  "peak_date": "2026-09-06T00:00:00", "latest": 19}
  },
  "points": [
    {"date": "2026-09-06T00:00:00", "n8n": 42, "zapier": 35, "is_partial": false}
  ]
}
```

The figures above are illustrative only.

When something goes wrong (bad input, rate limit, network error), the tool returns `{"error": "..."}` instead of raising. The model can then read the reason and tell the user, or change its arguments and try again.

## Getting started

### Prerequisites

- Python 3.10 or later
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey), or a Google Cloud project with Vertex AI enabled
- Outbound HTTPS access to `trends.google.com`

### Install

```bash
git clone https://github.com/Mo7a82/AI-Agent-MCP.git
cd AI-Agent-MCP

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

pip install -r requirements-dev.txt
```

### Configure

ADK reads the `.env` file inside the agent folder. `run_agent.py` also reads a `.env` in the repository root.

```bash
cp trends_agent/.env.example trends_agent/.env
cp .env.example .env             # only needed for run_agent.py
```

Then set your key:

```dotenv
GOOGLE_GENAI_USE_VERTEXAI=FALSE
GOOGLE_API_KEY=your-ai-studio-api-key
```

For Vertex AI, set `GOOGLE_GENAI_USE_VERTEXAI=TRUE`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION`, and sign in with `gcloud auth application-default login`.

### Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `GOOGLE_API_KEY` | none | Gemini API key (AI Studio) |
| `GOOGLE_GENAI_USE_VERTEXAI` | `FALSE` | Use Vertex AI instead of AI Studio |
| `TRENDS_AGENT_MODEL` | `gemini-2.5-flash` | Gemini model the agent uses |
| `TRENDS_HL` | `en-US` | Interface language sent to Google Trends |
| `TRENDS_TZ` | `0` | Timezone offset in minutes, positive west of UTC. Riyadh (UTC+3) is `-180` |
| `TRENDS_RETRIES` | `3` | Attempts when Google returns HTTP 429 |
| `TRENDS_BACKOFF_SECONDS` | `2.0` | First retry delay. It doubles on each attempt |

## Running

### ADK web UI

From the repository root:

```bash
adk web
```

Open http://localhost:8000, pick `trends_agent`, and ask a question. The Events panel shows every MCP tool call with its arguments and response, which is useful for debugging.

### ADK terminal chat

```bash
adk run trends_agent
```

### Command line runner

```bash
python run_agent.py "What is trending in Saudi Arabia right now?"
python run_agent.py                      # interactive chat
```

Tool calls are printed to stderr so you can see what the agent did:

```
  [tool] get_trending_now({'geo': 'SA', 'limit': 10})
```

### MCP server on its own

```bash
python -m trends_mcp.server
# or, after `pip install -e .`
trends-mcp
```

The server waits for JSON-RPC messages on stdin. To try the tools by hand, use the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector python -m trends_mcp.server
```

To use it from Claude Desktop, add this to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "google-trends": {
      "command": "/absolute/path/to/AI-Agent-MCP/.venv/bin/python",
      "args": ["-m", "trends_mcp.server"],
      "cwd": "/absolute/path/to/AI-Agent-MCP"
    }
  }
}
```

## Testing

```bash
python -m pytest -q                # offline: unit tests and stdio integration tests
python -m pytest -q --live         # also calls Google Trends for real
```

The offline suite covers:

- Shaping of pandas results into JSON for every tool, including empty results and missing sections
- Keyword validation (empty input, more than five terms)
- Retry with exponential backoff on HTTP 429, and giving up after the configured attempts
- Parsing of the Trending now RSS feed, including invalid XML
- Starting the real server over stdio, listing its six tools, checking their annotations, and confirming that bad input comes back as an error payload

GitHub Actions runs the offline suite on Python 3.11 and 3.13 for every push and pull request.

## Design decisions

- The Google Trends logic lives in `trends_client.py` and knows nothing about MCP. The server file only declares tools. This keeps the data code testable with plain mocks and lets you reuse it outside MCP.
- Daily trending searches come from the `trending/rss` feed. The `trending_searches` and `today_searches` endpoints in pytrends call endpoints that Google has retired, so they no longer return data reliably.
- Tools return errors as data. An exception would end the tool call with a generic failure, while an `error` field gives the model something it can explain or act on.
- Logs go to stderr because stdout carries the MCP protocol stream. Printing to stdout would corrupt it.
- The agent launches the server with the same Python interpreter (`sys.executable`) and sets `PYTHONPATH` to the repository root, so it works inside a virtual environment without extra setup.
- Interest values are relative within each request. The tool output and the agent instructions both say so, which stops the model from presenting them as search volumes.

## Limitations

- Google Trends has no official public API. pytrends uses the same endpoints as the Trends website, and Google can change or rate limit them at any time. If you send many requests in a short time you will see HTTP 429 errors. The server retries with backoff, but heavy use needs pauses between calls or a proxy.
- Values are scaled from 0 to 100 inside each request. Numbers from two separate calls cannot be compared directly. Put the terms in one call instead (up to five).
- Low-volume terms or small regions can return no data.
- Cloud servers and some corporate networks are blocked or throttled by Google more often than home connections.

## Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `Google Trends is rate limiting this client (HTTP 429)` | Too many requests. Wait a minute, raise `TRENDS_BACKOFF_SECONDS`, or run from a different network |
| `Network error while calling Google Trends` | No route to `trends.google.com`. Check firewall or proxy settings |
| Agent says it has no tools, or the MCP session times out | Run `python -m trends_mcp.server` by hand to see the import error, and make sure the virtual environment has the requirements installed |
| `adk web` does not list the agent | Start `adk web` from the repository root, the folder that contains `trends_agent/` |
| `Missing key inputs argument` from Gemini | `GOOGLE_API_KEY` is not set in `trends_agent/.env` |
| `ModuleNotFoundError: No module named 'mcp.server.fastmcp'` | Old code against MCP SDK 2.x. This project uses `mcp.server.mcpserver.MCPServer`, the 2.x name for FastMCP |

## Possible next steps

- Add a Streamable HTTP transport so the server can run as a shared service
- Cache responses for a few minutes to reduce rate limiting
- Add a tool that charts interest over time and returns an image
- Deploy the agent to Vertex AI Agent Engine or Cloud Run
