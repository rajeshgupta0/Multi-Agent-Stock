"""News processing (pure functions): company aliases, relevance, URL normalisation,
source classification and near-duplicate clustering. Rules: docs/data-sources.md → "News"."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from rapidfuzz import fuzz

from app.providers.news.base import RawNewsItem, SourceType

# ------------------------------------------------------------------ aliases

_LEGAL_SUFFIX = re.compile(
    r"[\s,]+(limited|ltd\.?|inc\.?|incorporated|corporation|corp\.?|plc|company|co\.?|"
    r"holdings?|group|n\.?v\.?|s\.?a\.?|ag)$",
    re.IGNORECASE,
)
_SECURITY_WORDS = re.compile(
    r"\s+(-\s+)?(american depositary shares?|ads|common stock|ordinary shares?|class [a-z]( shares?)?|"
    r"\(each representing.*\))\s*$",
    re.IGNORECASE,
)

# Single words that are ordinary English (or very generic) — never enough on their own.
COMMON_WORDS = frozenset(
    {
        "apple",
        "target",
        "gap",
        "visa",
        "shell",
        "meta",
        "block",
        "oracle",
        "square",
        "amazon",
        "ford",
        "general",
        "energy",
        "bank",
        "state",
        "power",
        "steel",
        "motors",
        "india",
        "united",
        "first",
        "capital",
        "global",
        "national",
        "american",
        "international",
        "reliance",
        "trust",
        "life",
        "health",
        "data",
        "cloud",
        "solar",
        "tata",
        "adani",
        "birla",
        "next",
        "zoom",
        "snap",
        "match",
        "coin",
        "box",
        "ring",
        "wave",
        "focus",
        "vision",
        "unity",
        "fortune",
        "summit",
    }
)

FINANCE_CONTEXT = re.compile(
    r"\b(shares?|stocks?|share price|nse|bse|nyse|nasdaq|sensex|nifty|earnings|quarter(ly)?|"
    r"q[1-4]|fy\d{2,4}|results|revenue|profits?|net income|dividends?|buyback|market cap|ipo|"
    r"analysts?|brokerage|guidance|investors?|rating|downgrade[sd]?|upgrade[sd]?|listed|"
    r"exchange filing|board meeting)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AliasSet:
    strong: tuple[str, ...]  # any one is enough (names, ISIN, distinctive ticker)
    ambiguous: tuple[str, ...]  # need a strong alias or a finance context alongside
    search_terms: tuple[str, ...]  # what keyword-search APIs are asked for


def short_name(name: str) -> str:
    s = _SECURITY_WORDS.sub("", name.strip())
    previous = None
    while previous != s:
        previous = s
        s = _LEGAL_SUFFIX.sub("", s).strip(" ,.-")
    return s or name.strip()


def _is_distinctive_ticker(symbol: str) -> bool:
    return len(symbol) >= 4 and symbol.isalpha() and symbol.lower() not in COMMON_WORDS


def build_aliases(names: Iterable[str], symbol: str, isin: str | None = None) -> AliasSet:
    strong: list[str] = []
    ambiguous: list[str] = []
    search: list[str] = []

    def add(target: list[str], value: str) -> None:
        if value and value.lower() not in {v.lower() for v in target}:
            target.append(value)

    for raw in names:
        if not raw:
            continue
        legal = _SECURITY_WORDS.sub("", raw.strip()).strip()
        short = short_name(raw)
        words = short.split()
        single_generic = len(words) == 1 and (short.lower() in COMMON_WORDS or len(short) < 4)
        add(ambiguous if single_generic else strong, short)
        add(search, short)
        if legal.lower() != short.lower():
            add(strong, legal)
        if not single_generic:
            add(strong, f"{short} Ltd")
        if len(words) >= 3:
            prefix = " ".join(words[:2])  # e.g. "Tata Consultancy"
            if prefix.split()[-1].lower() not in COMMON_WORDS:
                add(strong, prefix)
                add(search, prefix)
    symbol = symbol.strip().upper()
    if _is_distinctive_ticker(symbol):
        add(strong, symbol)
        add(search, symbol)
    else:
        add(ambiguous, symbol)
    if isin:
        add(strong, isin.upper())
    return AliasSet(tuple(strong), tuple(ambiguous), tuple(search))


# ------------------------------------------------------------------ relevance

DESCRIPTION_WINDOW = 300


@dataclass(frozen=True)
class Relevance:
    accepted: bool
    score: float  # 0..1
    reason: str


def _find(alias: str, text: str) -> bool:
    if not text:
        return False
    if alias.isupper() and " " not in alias:  # tickers and ISINs: exact case, whole word
        return re.search(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", text) is not None
    return re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text, re.IGNORECASE) is not None


def score_relevance(item: RawNewsItem, aliases: AliasSet) -> Relevance:
    """Require an alias in the headline or the first 300 characters of the description.

    Ambiguous aliases (short tickers like "TCS", generic one-word names) count only alongside a
    strong alias or a finance context, unless the item came from a company-filtered source.
    Without any alias only a per-company official feed is accepted.
    """
    headline = item.headline or ""
    desc = (item.description or "")[:DESCRIPTION_WINDOW]
    official_feed = item.company_filtered and item.source_type != "news"

    for alias in aliases.strong:
        if _find(alias, headline):
            return Relevance(True, 1.0, f"alias '{alias}' in headline")
    for alias in aliases.strong:
        if _find(alias, desc):
            return Relevance(True, 0.8, f"alias '{alias}' in description")
    for alias in aliases.ambiguous:
        where = (
            "headline" if _find(alias, headline) else "description" if _find(alias, desc) else None
        )
        if where is None:
            continue
        context = FINANCE_CONTEXT.search(f"{headline} {desc}")
        if context:
            return Relevance(
                True,
                0.6,
                f"ambiguous alias '{alias}' in {where} with finance context '{context.group(0)}'",
            )
        if item.company_filtered:
            return Relevance(
                True,
                0.5,
                f"ambiguous alias '{alias}' in {where}; source is company-filtered ({item.provider})",
            )
        return Relevance(
            False, 0.0, f"ambiguous alias '{alias}' without the company name or a finance context"
        )
    if official_feed:
        return Relevance(True, 1.0, f"official source for this company ({item.provider})")
    if item.company_filtered:
        # Live check: "company" news feeds (yfinance, Finnhub) also return market roundups and
        # other companies' stories, so the source's own filter is not enough without an alias.
        return Relevance(
            False,
            0.0,
            f"returned by a company-filtered source ({item.provider}) but no company alias in "
            "the headline or first 300 characters of the description",
        )
    return Relevance(
        False, 0.0, "no company alias in the headline or first 300 characters of the description"
    )


# ------------------------------------------------------------------ URLs

TRACKING_PARAMS = frozenset(
    {
        "gclid",
        "fbclid",
        "dclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "ocid",
        "cmpid",
        "ref",
        "ref_src",
        "ref_url",
        "guccounter",
        "yclid",
        "_hsenc",
        "_hsmi",
        "mkt_tok",
        "smid",
        "taid",
        "soc_src",
        "soc_trk",
        "spm",
        "ito",
    }
)
TRACKING_PREFIXES = ("utm_", "ns_", "pk_", "hsa_", "guce_")


def normalize_url(url: str) -> str:
    """Lowercase scheme/host, https, drop 'www.', default ports, fragments, tracking
    parameters and trailing slashes; sort the remaining query parameters."""
    parts = urlsplit(url.strip())
    scheme = "https" if parts.scheme.lower() in ("http", "https", "") else parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = parts.port
    netloc = host if port in (None, 80, 443) else f"{host}:{port}"
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS and not k.lower().startswith(TRACKING_PREFIXES)
    )
    path = parts.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    return urlunsplit((scheme, netloc, path, urlencode(query), ""))


def host_of(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


# ------------------------------------------------------------------ classification

REGULATOR_HOSTS = ("sec.gov",)
EXCHANGE_HOSTS = ("nseindia.com", "bseindia.com")


def classify_source(item: RawNewsItem, company_website: str | None = None) -> SourceType:
    """Provider-declared official items keep their type. A 'news' item is reclassified when its
    URL is on a regulator, an exchange, or the company's own website."""
    if item.source_type != "news":
        return item.source_type
    host = host_of(item.url)
    if any(host == h or host.endswith("." + h) for h in REGULATOR_HOSTS):
        return "regulatory_filing"
    if any(host == h or host.endswith("." + h) for h in EXCHANGE_HOSTS):
        return "official_announcement"
    if company_website:
        company_host = host_of(
            company_website if "//" in company_website else f"https://{company_website}"
        )
        if company_host and (host == company_host or host.endswith("." + company_host)):
            return "official_announcement"
    return "news"


# ------------------------------------------------------------------ de-duplication

CLUSTER_SIMILARITY = 90  # rapidfuzz token_set_ratio
CLUSTER_WINDOW = timedelta(hours=48)
MIN_TOKENS = 4  # very short headlines only cluster when identical
MIN_TOKEN_RATIO = 0.6  # avoid "Infosys shares" matching every longer Infosys headline
_PUBLISHER_SUFFIX = re.compile(r"\s+[-|–—]\s+[^-|–—]{1,40}$")
_PUNCT = re.compile(r"[^\w\s%]")


def normalize_headline(headline: str) -> str:
    h = _PUBLISHER_SUFFIX.sub("", headline.strip())  # "… - Reuters"
    return re.sub(r"\s+", " ", _PUNCT.sub(" ", h.lower())).strip()


@dataclass(frozen=True)
class ClusterInput:
    key: str  # normalised URL
    headline: str
    published_at: datetime | None
    cluster_id: uuid.UUID | None = None


def _similar(a: str, b: str) -> bool:
    if a == b:
        return True
    ta, tb = a.split(), b.split()
    short, long_ = sorted((len(ta), len(tb)))
    if short < MIN_TOKENS or short / max(long_, 1) < MIN_TOKEN_RATIO:
        return False
    return fuzz.token_set_ratio(a, b) >= CLUSTER_SIMILARITY


def cluster_headlines(items: Sequence[ClusterInput]) -> dict[str, uuid.UUID]:
    """Single-linkage clusters of near-duplicate headlines published within 48 hours of each
    other. Every member is kept; existing cluster ids are reused so ids stay stable."""
    norm = [normalize_headline(i.headline) for i in items]
    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i], items[j]
            if a.published_at is not None and b.published_at is not None:
                if abs(a.published_at - b.published_at) > CLUSTER_WINDOW:
                    continue
            elif norm[i] != norm[j]:
                continue  # undated items cluster only on identical headlines
            if _similar(norm[i], norm[j]):
                parent[find(i)] = find(j)

    groups: dict[int, list[int]] = {}
    for i in range(len(items)):
        groups.setdefault(find(i), []).append(i)
    out: dict[str, uuid.UUID] = {}
    for members in groups.values():
        existing = sorted(str(items[m].cluster_id) for m in members if items[m].cluster_id)
        cid = uuid.UUID(existing[0]) if existing else uuid.uuid4()
        for m in members:
            out[items[m].key] = cid
    return out


SNIPPET_MAX = 500


def snippet(text: str | None, limit: int = SNIPPET_MAX) -> str | None:
    """A short excerpt (never the full article): at most `limit` characters, cut at a word."""
    if not text:
        return None
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0]
    return cut + "…"
