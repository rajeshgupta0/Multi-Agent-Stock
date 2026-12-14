"""News rules: aliases, relevance (incl. false positives), URL normalisation, classification,
de-duplication, snippets and safe feed parsing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.providers.news.base import RawNewsItem
from app.providers.news.feeds import parse_feed
from app.services.news_text import (
    ClusterInput,
    build_aliases,
    classify_source,
    cluster_headlines,
    normalize_headline,
    normalize_url,
    score_relevance,
    short_name,
    snippet,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "news"
INFY = build_aliases(
    ["Infosys Limited", "Infosys Limited American Depositary Shares"], "INFY", "INE009A01021"
)
TCS = build_aliases(["Tata Consultancy Services Limited"], "TCS", "INE467B01029")
APPLE = build_aliases(["Apple Inc."], "AAPL")


def item(headline: str, description: str | None = None, **kw: Any) -> RawNewsItem:
    return RawNewsItem(
        headline=headline,
        url="https://example.test/a",
        provider="test",
        description=description,
        **kw,
    )


# ------------------------------------------------------------------ aliases


def test_short_names() -> None:
    assert short_name("Infosys Limited") == "Infosys"
    assert short_name("Infosys Limited American Depositary Shares") == "Infosys"
    assert short_name("Tata Consultancy Services Limited") == "Tata Consultancy Services"
    assert short_name("Apple Inc.") == "Apple"
    assert short_name("Reliance Industries Ltd.") == "Reliance Industries"


def test_infosys_aliases() -> None:
    assert {"Infosys", "Infosys Limited", "Infosys Ltd", "INFY", "INE009A01021"} <= set(INFY.strong)
    assert INFY.ambiguous == ()
    assert INFY.search_terms[:2] == ("Infosys", "INFY")


def test_tcs_ticker_is_ambiguous_but_names_are_strong() -> None:
    assert "TCS" in TCS.ambiguous and "TCS" not in TCS.strong
    assert {"Tata Consultancy Services", "Tata Consultancy"} <= set(TCS.strong)


def test_common_word_name_is_ambiguous() -> None:
    assert "Apple" in APPLE.ambiguous
    assert "Apple Inc." in APPLE.strong and "AAPL" in APPLE.strong


# ------------------------------------------------------------------ relevance


def test_alias_in_headline_or_description() -> None:
    r = score_relevance(item("Infosys shares rise"), INFY)
    assert r.accepted and r.score == 1.0 and r.reason == "alias 'Infosys' in headline"
    r = score_relevance(
        item("European bank signs deal", "Infosys Ltd will modernise its systems."), INFY
    )
    assert r.accepted and r.score == 0.8 and "description" in r.reason


def test_alias_beyond_300_characters_does_not_count() -> None:
    desc = ("x " * 160) + "Infosys"
    assert not score_relevance(item("Market wrap", desc), INFY).accepted


def test_ticker_matches_whole_word_case_sensitive() -> None:
    assert score_relevance(item("INFY ADR gains"), INFY).accepted
    assert not score_relevance(item("Infyniti launches a new car"), INFY).accepted
    assert not score_relevance(item("infy is a nickname"), INFY).accepted


@pytest.mark.parametrize(
    ("headline", "description", "accepted", "score"),
    [
        ("TCS conference on teaching computer science opens", "Teachers gather.", False, 0.0),
        ("Marathon sponsored by TCS draws record runners", "Runners turned out.", False, 0.0),
        ("TCS shares climb 3% in early trade", "The stock gained on the NSE.", True, 0.6),
        ("Tata Consultancy Services wins contract", None, True, 1.0),
        ("Tata Consultancy bags order", None, True, 1.0),
    ],
)
def test_ambiguous_ticker_false_positives(
    headline: str, description: str | None, accepted: bool, score: float
) -> None:
    r = score_relevance(item(headline, description), TCS)
    assert (r.accepted, r.score) == (accepted, score), r.reason


def test_company_filtered_source_relaxes_ambiguity() -> None:
    r = score_relevance(item("TCS marathon draws runners", company_filtered=True), TCS)
    assert r.accepted and r.score == 0.5 and "company-filtered" in r.reason
    r = score_relevance(item("ADR holders weigh outlook", company_filtered=True), INFY)
    assert not r.accepted and "no company alias" in r.reason


def test_common_word_company_needs_context() -> None:
    assert not score_relevance(item("Apple pie recipes for the holidays"), APPLE).accepted
    assert score_relevance(item("Apple shares fall after earnings"), APPLE).score == 0.6
    assert score_relevance(item("Apple Inc. opens new store"), APPLE).score == 1.0


def test_official_company_feed_is_relevant() -> None:
    r = score_relevance(
        item(
            "Company to host investor day",
            source_type="official_announcement",
            company_filtered=True,
        ),
        INFY,
    )
    assert r.accepted and r.score == 1.0 and "official source" in r.reason


def test_unrelated_is_rejected_with_reason() -> None:
    r = score_relevance(item("Ten technology stocks to watch"), INFY)
    assert not r.accepted and r.reason.startswith("no company alias")


# ------------------------------------------------------------------ URLs


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "https://www.example-wire.test/markets/infosys-results?utm_source=newsapi&utm_medium=feed&id=42",
            "https://example-wire.test/markets/infosys-results?id=42",
        ),
        (
            "http://example-wire.test/markets/infosys-results?id=42&utm_campaign=x",
            "https://example-wire.test/markets/infosys-results?id=42",
        ),
        (
            "https://Example.TEST:443/a/b/?b=2&a=1&fbclid=abc#section",
            "https://example.test/a/b?a=1&b=2",
        ),
        (
            "https://exampledaily.test/infosys-shares-rise/",
            "https://exampledaily.test/infosys-shares-rise",
        ),
        ("https://example.test", "https://example.test/"),
        ("https://example.test:8080/x?gclid=1&ref=tw&page=2", "https://example.test:8080/x?page=2"),
    ],
)
def test_normalize_url(raw: str, expected: str) -> None:
    assert normalize_url(raw) == expected


# ------------------------------------------------------------------ classification


def test_official_vs_news_classification() -> None:
    assert classify_source(item("x")) == "news"
    sec = RawNewsItem(
        headline="x", url="https://www.sec.gov/Archives/edgar/data/1/2/a.htm", provider="newsapi"
    )
    assert classify_source(sec) == "regulatory_filing"
    nse = RawNewsItem(
        headline="x", url="https://nsearchives.nseindia.com/corporate/x.pdf", provider="gdelt"
    )
    assert classify_source(nse) == "official_announcement"
    own = RawNewsItem(
        headline="x", url="https://www.infosys.com/investors/news.html", provider="newsapi"
    )
    assert classify_source(own, "https://www.infosys.com") == "official_announcement"
    assert classify_source(own, None) == "news"
    declared = RawNewsItem(
        headline="x",
        url="https://feeds.test/a",
        provider="sec_edgar_filings",
        source_type="regulatory_filing",
    )
    assert classify_source(declared) == "regulatory_filing"


# ------------------------------------------------------------------ de-duplication

T0 = datetime(2026, 12, 2, 6, 0, tzinfo=UTC)


def test_near_duplicates_cluster_within_48h() -> None:
    items = [
        ClusterInput("a", "Infosys shares rise after quarterly results beat estimates", T0),
        ClusterInput(
            "b",
            "Infosys shares rise after quarterly results beat estimates - Example Daily",
            T0 + timedelta(hours=3),
        ),
        ClusterInput(
            "c",
            "Infosys Shares Rise After Quarterly Results Beat Estimates!",
            T0 + timedelta(hours=40),
        ),
        ClusterInput("d", "Infosys expands development campus in Mysuru", T0),
    ]
    clusters = cluster_headlines(items)
    assert clusters["a"] == clusters["b"] == clusters["c"]
    assert clusters["d"] != clusters["a"]


def test_same_headline_outside_48h_is_a_new_cluster() -> None:
    items = [
        ClusterInput("a", "Infosys announces quarterly dividend for shareholders", T0),
        ClusterInput(
            "b", "Infosys announces quarterly dividend for shareholders", T0 + timedelta(hours=72)
        ),
    ]
    clusters = cluster_headlines(items)
    assert clusters["a"] != clusters["b"]


def test_short_subset_headline_does_not_swallow_others() -> None:
    items = [
        ClusterInput("a", "Infosys shares", T0),
        ClusterInput("b", "Infosys shares fall five percent on weak guidance", T0),
    ]
    clusters = cluster_headlines(items)
    assert clusters["a"] != clusters["b"]


def test_existing_cluster_ids_are_reused() -> None:
    existing = uuid.uuid4()
    items = [
        ClusterInput("a", "Infosys wins large banking deal in Europe", T0, existing),
        ClusterInput("b", "Infosys wins large banking deal in Europe - Wire", T0),
    ]
    assert set(cluster_headlines(items).values()) == {existing}


def test_normalize_headline() -> None:
    assert (
        normalize_headline("Infosys Q2 results: profit up 5% - Reuters")
        == "infosys q2 results profit up 5%"
    )


# ------------------------------------------------------------------ snippet & feeds


def test_snippet_never_exceeds_500_chars() -> None:
    text = "word " * 400
    s = snippet(text)
    assert s is not None and len(s) <= 500 and s.endswith("…")
    assert snippet("short") == "short" and snippet(None) is None


def test_rss_and_atom_parsing() -> None:
    rss = parse_feed((FIXTURES / "nse_announcements.xml").read_text(encoding="utf-8"))
    assert rss[0].title == "Infosys Limited - Outcome of Board Meeting"
    assert (
        rss[0].summary
        == "Infosys Limited has informed the Exchange about the outcome of the board meeting."
    )
    assert rss[0].published == datetime(2026, 11, 30, 4, 45, tzinfo=UTC)  # 10:15 IST
    atom = parse_feed((FIXTURES / "ir_feed.atom").read_text(encoding="utf-8"))
    assert atom[0].link == "https://ir.example.test/news/investor-day"


def test_unsafe_or_invalid_xml_is_rejected() -> None:
    billion_laughs = (
        '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]>'
        "<rss><channel><item><title>&lol2;</title><link>x</link></item></channel></rss>"
    )
    with pytest.raises(ValueError):
        parse_feed(billion_laughs)
    with pytest.raises(ValueError):
        parse_feed("<html><body>not a feed</body></html>")
    with pytest.raises(ValueError):
        parse_feed("not xml at all")
