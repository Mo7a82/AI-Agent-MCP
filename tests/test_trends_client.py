"""Unit tests for the Google Trends wrapper. No network access needed."""

from __future__ import annotations

from unittest.mock import MagicMock

import pandas as pd
import pytest
from pytrends.exceptions import TooManyRequestsError

from trends_mcp.trends_client import GoogleTrendsClient, TrendsError, TrendsSettings

SETTINGS = TrendsSettings(retries=3, backoff_seconds=0)


def make_client(fake: MagicMock, http_get=None) -> GoogleTrendsClient:
    return GoogleTrendsClient(settings=SETTINGS, trendreq_factory=lambda: fake, http_get=http_get)


def test_interest_over_time_shapes_points_and_summary():
    idx = pd.to_datetime(["2026-01-04", "2026-01-11", "2026-01-18"])
    df = pd.DataFrame({"python": [40, 100, 70], "java": [30, 35, 20], "isPartial": [False, False, True]}, index=idx)
    fake = MagicMock()
    fake.interest_over_time.return_value = df

    result = make_client(fake).interest_over_time(["python", " java "], geo="sa")

    fake.build_payload.assert_called_once_with(["python", "java"], cat=0, timeframe="today 12-m", geo="SA", gprop="")
    assert result["geo"] == "SA"
    assert result["points"][1] == {"date": "2026-01-11T00:00:00", "python": 100, "java": 35, "is_partial": False}
    assert result["summary"]["python"] == {"mean": 70.0, "max": 100, "peak_date": "2026-01-11T00:00:00", "latest": 70}


def test_interest_over_time_empty_result():
    fake = MagicMock()
    fake.interest_over_time.return_value = pd.DataFrame()
    result = make_client(fake).interest_over_time(["obscure term"])
    assert result["points"] == [] and result["summary"] == {} and result["geo"] == "WORLDWIDE"


@pytest.mark.parametrize("keywords", [[], ["  "], ["a", "b", "c", "d", "e", "f"]])
def test_keyword_validation(keywords):
    with pytest.raises(TrendsError):
        make_client(MagicMock()).interest_over_time(keywords)


def test_interest_by_region_sorts_and_drops_zero_rows():
    df = pd.DataFrame(
        {"geoCode": ["SA", "AE", "QA"], "ai": [60, 100, 0]},
        index=pd.Index(["Saudi Arabia", "United Arab Emirates", "Qatar"], name="geoName"),
    )
    fake = MagicMock()
    fake.interest_by_region.return_value = df

    result = make_client(fake).interest_by_region(["ai"], resolution="country")

    assert [r["region"] for r in result["regions"]] == ["United Arab Emirates", "Saudi Arabia"]
    assert result["regions"][0] == {"region": "United Arab Emirates", "geo_code": "AE", "ai": 100}


def test_interest_by_region_rejects_bad_resolution():
    with pytest.raises(TrendsError):
        make_client(MagicMock()).interest_by_region(["ai"], resolution="PLANET")


def test_related_queries_handles_missing_rising():
    fake = MagicMock()
    fake.related_queries.return_value = {
        "n8n": {"top": pd.DataFrame({"query": ["n8n ai", "n8n docker"], "value": [100, 80]}), "rising": None}
    }
    result = make_client(fake).related_queries("n8n", limit=1)
    assert result["top"] == [{"query": "n8n ai", "value": 100}]
    assert result["rising"] == []


def test_related_topics_keeps_useful_columns():
    fake = MagicMock()
    fake.related_topics.return_value = {
        "rag": {
            "top": pd.DataFrame(
                {"topic_title": ["Retrieval"], "topic_type": ["Topic"], "value": [100], "formattedValue": ["100"],
                 "topic_mid": ["/m/1"], "hasData": [True], "link": ["/x"]}
            ),
            "rising": pd.DataFrame(),
        }
    }
    result = make_client(fake).related_topics("rag")
    assert result["top"] == [
        {"topic_title": "Retrieval", "topic_type": "Topic", "value": 100, "formattedValue": "100", "topic_mid": "/m/1"}
    ]


def test_suggestions():
    fake = MagicMock()
    fake.suggestions.return_value = [{"mid": "/m/05z1_", "title": "Python", "type": "Programming language"}]
    result = make_client(fake).suggestions("python")
    assert result["suggestions"] == [{"title": "Python", "type": "Programming language", "mid": "/m/05z1_"}]


def test_retries_on_rate_limit_then_succeeds():
    fake = MagicMock()
    fake.suggestions.side_effect = [TooManyRequestsError.__new__(TooManyRequestsError), []]
    assert make_client(fake).suggestions("x") == {"keyword": "x", "suggestions": []}
    assert fake.suggestions.call_count == 2


def test_rate_limit_gives_up_after_retries():
    fake = MagicMock()
    fake.suggestions.side_effect = TooManyRequestsError.__new__(TooManyRequestsError)
    with pytest.raises(TrendsError, match="rate limiting"):
        make_client(fake).suggestions("x")
    assert fake.suggestions.call_count == 3


RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0"><channel>
<item><title>riyadh season</title><ht:approx_traffic>50000+</ht:approx_traffic>
<pubDate>Sun, 29 Nov 2026 06:00:00 +0300</pubDate>
<ht:news_item><ht:news_item_title>Opening night</ht:news_item_title>
<ht:news_item_url>https://example.com/a</ht:news_item_url><ht:news_item_source>Example</ht:news_item_source></ht:news_item>
</item>
<item><title>al hilal</title><ht:approx_traffic>20000+</ht:approx_traffic></item>
</channel></rss>"""


def test_trending_now_parses_rss():
    resp = MagicMock(content=RSS)
    http_get = MagicMock(return_value=resp)

    result = make_client(MagicMock(), http_get=http_get).trending_now(geo="sa", limit=5)

    assert http_get.call_args.kwargs["params"] == {"geo": "SA"}
    assert result["count"] == 2
    assert result["trends"][0] == {
        "title": "riyadh season",
        "approx_traffic": "50000+",
        "published": "Sun, 29 Nov 2026 06:00:00 +0300",
        "news": [{"title": "Opening night", "source": "Example", "url": "https://example.com/a"}],
    }
    assert result["trends"][1]["news"] == []


def test_trending_now_bad_xml():
    http_get = MagicMock(return_value=MagicMock(content=b"<html>blocked"))
    with pytest.raises(TrendsError, match="parse"):
        make_client(MagicMock(), http_get=http_get).trending_now()
