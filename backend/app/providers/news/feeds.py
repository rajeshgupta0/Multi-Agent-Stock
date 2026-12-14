"""RSS 2.0 / Atom parsing (defusedxml: safe against entity-expansion and external-entity XML)."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
ATOM = "{http://www.w3.org/2005/Atom}"


@dataclass(frozen=True)
class FeedEntry:
    title: str
    link: str
    published: datetime | None
    summary: str | None


def clean_text(value: str | None) -> str | None:
    """Strip HTML tags and entities; collapse whitespace."""
    if not value:
        return None
    text = _SPACE.sub(" ", html.unescape(_TAG.sub(" ", value))).strip()
    return text or None


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    try:
        dt = parsedate_to_datetime(value)  # RFC 822 (RSS)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))  # ISO 8601 (Atom)
        except ValueError:
            return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _text(el: Element | None, tag: str) -> str | None:
    if el is None:
        return None
    child = el.find(tag)
    return child.text if child is not None and child.text else None


def parse_feed(xml_text: str) -> list[FeedEntry]:
    """Entries from an RSS 2.0 or Atom document. Raises ValueError for anything else."""
    try:
        root = SafeET.fromstring(
            xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text
        )
    except Exception as exc:  # defusedxml raises several types for malformed or unsafe XML
        raise ValueError(f"not a valid feed: {type(exc).__name__}") from exc
    entries: list[FeedEntry] = []
    if root.tag == "rss" or root.find("channel") is not None:
        for item in root.iter("item"):
            title = clean_text(_text(item, "title"))
            link = (_text(item, "link") or _text(item, "guid") or "").strip()
            if title and link:
                entries.append(
                    FeedEntry(
                        title=title,
                        link=link,
                        published=parse_date(_text(item, "pubDate")),
                        summary=clean_text(_text(item, "description")),
                    )
                )
        return entries
    if root.tag == f"{ATOM}feed":
        for entry in root.iter(f"{ATOM}entry"):
            title = clean_text(_text(entry, f"{ATOM}title"))
            # Element truthiness depends on children, so compare with None explicitly.
            link_el = entry.find(f"{ATOM}link[@rel='alternate']")
            if link_el is None:
                link_el = entry.find(f"{ATOM}link")
            link = (link_el.get("href") if link_el is not None else "") or ""
            if title and link:
                entries.append(
                    FeedEntry(
                        title=title,
                        link=link.strip(),
                        published=parse_date(
                            _text(entry, f"{ATOM}published") or _text(entry, f"{ATOM}updated")
                        ),
                        summary=clean_text(
                            _text(entry, f"{ATOM}summary") or _text(entry, f"{ATOM}content")
                        ),
                    )
                )
        return entries
    raise ValueError(f"unsupported feed root element <{root.tag}>")
