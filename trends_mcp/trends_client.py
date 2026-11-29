"""Thin wrapper around Google Trends.

Everything in this module returns plain JSON-friendly dicts and lists so the
MCP layer can hand results straight to the model. It knows nothing about MCP.

Two data sources are used:

* pytrends, the unofficial client for the Trends "explore" API
  (interest over time, interest by region, related queries and topics,
  keyword suggestions).
* The public "Trending now" RSS feed at trends.google.com/trending/rss,
  which replaced the old daily trends endpoint that pytrends still calls.
"""

from __future__ import annotations

import logging
import os
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Callable, TypeVar

import pandas as pd
import requests
from pytrends.exceptions import ResponseError, TooManyRequestsError
from pytrends.request import TrendReq

log = logging.getLogger(__name__)

T = TypeVar("T")

MAX_KEYWORDS = 5  # Google Trends compares at most five terms at once.
TRENDING_RSS_URL = "https://trends.google.com/trending/rss"
RSS_NS = {"ht": "https://trends.google.com/trending/rss"}

VALID_RESOLUTIONS = {"COUNTRY", "REGION", "CITY", "DMA"}
VALID_GPROP = {"", "images", "news", "youtube", "froogle"}


class TrendsError(RuntimeError):
    """Raised when Google Trends returns an error or the input is invalid."""


@dataclass(frozen=True)
class TrendsSettings:
    """Runtime settings, read from environment variables."""

    hl: str = "en-US"
    tz: int = 0
    retries: int = 3
    backoff_seconds: float = 2.0
    timeout: tuple[float, float] = (10.0, 30.0)

    @classmethod
    def from_env(cls) -> "TrendsSettings":
        return cls(
            hl=os.getenv("TRENDS_HL", "en-US"),
            tz=int(os.getenv("TRENDS_TZ", "0")),
            retries=int(os.getenv("TRENDS_RETRIES", "3")),
            backoff_seconds=float(os.getenv("TRENDS_BACKOFF_SECONDS", "2.0")),
        )


def _clean_keywords(keywords: list[str]) -> list[str]:
    cleaned = [k.strip() for k in keywords if k and k.strip()]
    if not cleaned:
        raise TrendsError("Provide at least one keyword.")
    if len(cleaned) > MAX_KEYWORDS:
        raise TrendsError(f"Google Trends accepts at most {MAX_KEYWORDS} keywords per request.")
    return cleaned


def _df_to_records(df: pd.DataFrame | None, limit: int | None = None) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    if limit is not None:
        df = df.head(limit)
    df = df.astype(object).where(pd.notna(df), None)
    records = df.to_dict(orient="records")
    for row in records:
        for key, value in row.items():
            if hasattr(value, "item"):  # numpy scalar -> Python scalar
                row[key] = value.item()
    return records


class GoogleTrendsClient:
    """Fetches live data from Google Trends with retry on rate limits."""

    def __init__(
        self,
        settings: TrendsSettings | None = None,
        trendreq_factory: Callable[[], TrendReq] | None = None,
        http_get: Callable[..., requests.Response] | None = None,
    ) -> None:
        self.settings = settings or TrendsSettings.from_env()
        self._trendreq_factory = trendreq_factory or self._default_trendreq
        self._http_get = http_get or requests.get

    def _default_trendreq(self) -> TrendReq:
        return TrendReq(hl=self.settings.hl, tz=self.settings.tz, timeout=self.settings.timeout)

    def _with_retry(self, fn: Callable[[], T]) -> T:
        attempts = max(1, self.settings.retries)
        for attempt in range(1, attempts + 1):
            try:
                return fn()
            except TooManyRequestsError as exc:
                if attempt == attempts:
                    raise TrendsError(
                        "Google Trends is rate limiting this client (HTTP 429). Wait a minute and try again."
                    ) from exc
                delay = self.settings.backoff_seconds * (2 ** (attempt - 1))
                log.warning("Rate limited by Google Trends, retrying in %.1fs", delay)
                time.sleep(delay)
            except ResponseError as exc:
                raise TrendsError(f"Google Trends returned an error: {exc}") from exc
            except requests.RequestException as exc:
                raise TrendsError(f"Network error while calling Google Trends: {exc}") from exc
        raise AssertionError("unreachable")

    def _payload(self, keywords: list[str], timeframe: str, geo: str, category: int, gprop: str) -> TrendReq:
        if gprop not in VALID_GPROP:
            raise TrendsError(f"gprop must be one of {sorted(VALID_GPROP)}.")
        pytrends = self._trendreq_factory()
        pytrends.build_payload(keywords, cat=category, timeframe=timeframe, geo=geo.upper(), gprop=gprop)
        return pytrends

    # Explore API -----------------------------------------------------------

    def interest_over_time(
        self,
        keywords: list[str],
        timeframe: str = "today 12-m",
        geo: str = "",
        category: int = 0,
        gprop: str = "",
    ) -> dict[str, Any]:
        kws = _clean_keywords(keywords)

        def call() -> pd.DataFrame:
            return self._payload(kws, timeframe, geo, category, gprop).interest_over_time()

        df = self._with_retry(call)
        points: list[dict[str, Any]] = []
        summary: dict[str, dict[str, Any]] = {}
        if df is not None and not df.empty:
            partial = df["isPartial"] if "isPartial" in df.columns else None
            values = df.drop(columns=["isPartial"], errors="ignore")
            for ts, row in values.iterrows():
                point = {"date": pd.Timestamp(ts).isoformat()}
                point.update({k: int(row[k]) for k in kws if k in row})
                if partial is not None:
                    point["is_partial"] = bool(partial.loc[ts])
                points.append(point)
            for k in kws:
                if k in values.columns:
                    col = values[k]
                    summary[k] = {
                        "mean": round(float(col.mean()), 2),
                        "max": int(col.max()),
                        "peak_date": pd.Timestamp(col.idxmax()).isoformat(),
                        "latest": int(col.iloc[-1]),
                    }
        return {
            "keywords": kws,
            "timeframe": timeframe,
            "geo": geo.upper() or "WORLDWIDE",
            "note": "Values are relative search interest from 0 to 100, where 100 is the peak in this window.",
            "summary": summary,
            "points": points,
        }

    def interest_by_region(
        self,
        keywords: list[str],
        timeframe: str = "today 12-m",
        geo: str = "",
        resolution: str = "COUNTRY",
        include_low_volume: bool = False,
        limit: int = 25,
    ) -> dict[str, Any]:
        kws = _clean_keywords(keywords)
        resolution = resolution.upper()
        if resolution not in VALID_RESOLUTIONS:
            raise TrendsError(f"resolution must be one of {sorted(VALID_RESOLUTIONS)}.")

        def call() -> pd.DataFrame:
            pytrends = self._payload(kws, timeframe, geo, 0, "")
            return pytrends.interest_by_region(resolution=resolution, inc_low_vol=include_low_volume, inc_geo_code=True)

        df = self._with_retry(call)
        rows: list[dict[str, Any]] = []
        if df is not None and not df.empty:
            df = df.sort_values(by=kws[0], ascending=False)
            df = df[(df[kws].sum(axis=1)) > 0]
            df = df.reset_index().rename(columns={"geoName": "region", "geoCode": "geo_code"})
            rows = _df_to_records(df, limit)
        return {
            "keywords": kws,
            "timeframe": timeframe,
            "geo": geo.upper() or "WORLDWIDE",
            "resolution": resolution,
            "regions": rows,
        }

    def related_queries(
        self, keyword: str, timeframe: str = "today 12-m", geo: str = "", limit: int = 10
    ) -> dict[str, Any]:
        kw = _clean_keywords([keyword])[0]

        def call() -> dict:
            return self._payload([kw], timeframe, geo, 0, "").related_queries()

        data = self._with_retry(call) or {}
        block = data.get(kw) or {}
        return {
            "keyword": kw,
            "timeframe": timeframe,
            "geo": geo.upper() or "WORLDWIDE",
            "top": _df_to_records(block.get("top"), limit),
            "rising": _df_to_records(block.get("rising"), limit),
        }

    def related_topics(
        self, keyword: str, timeframe: str = "today 12-m", geo: str = "", limit: int = 10
    ) -> dict[str, Any]:
        kw = _clean_keywords([keyword])[0]

        def call() -> dict:
            return self._payload([kw], timeframe, geo, 0, "").related_topics()

        data = self._with_retry(call) or {}
        block = data.get(kw) or {}
        keep = ["topic_title", "topic_type", "value", "formattedValue", "topic_mid"]

        def shape(df: pd.DataFrame | None) -> list[dict[str, Any]]:
            if df is None or df.empty:
                return []
            cols = [c for c in keep if c in df.columns]
            return _df_to_records(df[cols], limit)

        return {
            "keyword": kw,
            "timeframe": timeframe,
            "geo": geo.upper() or "WORLDWIDE",
            "top": shape(block.get("top")),
            "rising": shape(block.get("rising")),
        }

    def suggestions(self, keyword: str) -> dict[str, Any]:
        kw = _clean_keywords([keyword])[0]
        items = self._with_retry(lambda: self._trendreq_factory().suggestions(kw)) or []
        return {
            "keyword": kw,
            "suggestions": [
                {"title": i.get("title"), "type": i.get("type"), "mid": i.get("mid")} for i in items
            ],
        }

    # Trending now RSS ------------------------------------------------------

    def trending_now(self, geo: str = "US", limit: int = 20) -> dict[str, Any]:
        geo = (geo or "US").upper()

        def call() -> requests.Response:
            resp = self._http_get(
                TRENDING_RSS_URL,
                params={"geo": geo},
                timeout=self.settings.timeout,
                headers={"User-Agent": "trends-mcp/1.0"},
            )
            resp.raise_for_status()
            return resp

        resp = self._with_retry(call)
        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError as exc:
            raise TrendsError(f"Could not parse the trending RSS feed for geo={geo}.") from exc

        def text(node: ET.Element, path: str) -> str | None:
            found = node.find(path, RSS_NS)
            return found.text.strip() if found is not None and found.text else None

        items = []
        for item in root.iter("item"):
            news = [
                {
                    "title": text(n, "ht:news_item_title"),
                    "source": text(n, "ht:news_item_source"),
                    "url": text(n, "ht:news_item_url"),
                }
                for n in item.findall("ht:news_item", RSS_NS)
            ]
            items.append(
                {
                    "title": text(item, "title"),
                    "approx_traffic": text(item, "ht:approx_traffic"),
                    "published": text(item, "pubDate"),
                    "news": news[:3],
                }
            )
            if len(items) >= limit:
                break
        return {"geo": geo, "count": len(items), "trends": items}
