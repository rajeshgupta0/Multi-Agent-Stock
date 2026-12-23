"""The report's source list, one entry per URL and retrieval time (table source_documents)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from app.agents.common.schemas import Provenance
from app.agents.fundamental.schemas import FundamentalOutput
from app.supervisor.consolidate import ConsolidatedResearch

from .models import SectionId, SourceEntry, SourceType

NAMESPACE = uuid.UUID("5e1f0c52-6a3e-4b7e-9a53-0f7a3a0c8e11")
KIND_TITLE: dict[str, str] = {
    "market_data": "Daily prices",
    "company_profile": "Company profile",
    "financial_statement": "Financial statements",
    "benchmark": "Benchmark index prices",
}


class SourceBook:
    """Collects sources while the sections are built, then numbers them in a stable order."""

    def __init__(self, doc: ConsolidatedResearch) -> None:
        self.doc = doc
        self.entries: dict[tuple[str, datetime], SourceEntry] = {}
        self.market: list[str] = []
        self.rates: list[str] = []  # exchange rates used to convert statement values
        self.statements: list[str] = []
        self.peers: list[str] = []
        self.profile: list[str] = []
        self.benchmark: list[str] = []
        self.by_url: dict[str, str] = {}
        self._collect()

    def add(
        self,
        source_type: SourceType,
        source_name: str,
        title: str,
        url: str | None,
        retrieved_at: datetime,
        *,
        published_at: datetime | None = None,
        as_of: date | None = None,
    ) -> str:
        key = (url or source_name, retrieved_at)
        if key not in self.entries:
            raw = f"{self.doc.task_id}|{key[0]}|{retrieved_at.isoformat()}"
            self.entries[key] = SourceEntry(
                source_id=str(uuid.uuid5(NAMESPACE, raw)),  # stable across report versions
                number=len(self.entries) + 1,
                source_type=source_type,
                title=title,
                source_name=source_name,
                url=url,
                published_at=published_at,
                retrieved_at=retrieved_at,
                as_of=as_of,
            )
        return self.entries[key].source_id

    def _provenance(self, p: Provenance, source_type: SourceType) -> str:
        return self.add(
            source_type,
            p.source,
            f"{KIND_TITLE[source_type]}: {self.doc.ticker} ({self.doc.market})"
            if source_type != "benchmark"
            else f"{KIND_TITLE[source_type]}: {self._benchmark_name()}",
            p.source_url,
            p.retrieved_at,
            as_of=p.as_of_date,
        )

    def _rate(self, p: Provenance) -> str:
        pair = p.source.split()[-1].removesuffix("=X")
        title = f"Exchange rate: {pair[:3]} to {pair[3:]}"
        return self.add(
            "market_data", p.source, title, p.source_url, p.retrieved_at, as_of=p.as_of_date
        )

    def _benchmark_name(self) -> str:
        risk = self.doc.risk
        info = risk.benchmark if risk else {}
        return str(info.get("name") or info.get("symbol") or "index")

    def _collect(self) -> None:
        doc = self.doc
        profile = doc.company_profile
        profile_at = profile.retrieved_at if profile else None
        for agent, out in doc.outputs().items():
            if agent == "news":
                continue
            for p in out.provenance:
                if p.source.endswith("=X"):
                    self._remember(self.rates, self._rate(p))
                elif agent == "risk" and self._is_benchmark(p):
                    self._remember(self.benchmark, self._provenance(p, "benchmark"))
                elif isinstance(out, FundamentalOutput) and p.as_of_date is None:
                    if p.retrieved_at == profile_at:
                        self._remember(self.profile, self._provenance(p, "company_profile"))
                    else:
                        self._remember(self.statements, self._provenance(p, "financial_statement"))
                else:
                    self._remember(self.market, self._provenance(p, "market_data"))
        comparison = doc.fundamental.peer_comparison if doc.fundamental else None
        for peer in comparison.peers if comparison else []:
            if found := peer.provenance:
                title = f"{KIND_TITLE['financial_statement']}: {peer.symbol} ({peer.exchange})"
                self._remember(
                    self.peers,
                    self.add(
                        "financial_statement",
                        found.source,
                        title,
                        found.source_url,
                        found.retrieved_at,
                    ),
                )
        if profile and profile.source and profile.retrieved_at and not self.profile:
            url = next((p.source_url for p in doc.provenance if p.source == profile.source), None)
            entry = Provenance(
                source=profile.source, source_url=url, retrieved_at=profile.retrieved_at
            )
            self._remember(self.profile, self._provenance(entry, "company_profile"))
        for a in doc.news.articles if doc.news else []:
            self.by_url[a.url] = self.add(
                a.source_type,
                a.source_name or a.provider,
                a.headline,
                a.url,
                a.retrieved_at,
                published_at=a.published_at,
            )

    def _is_benchmark(self, p: Provenance) -> bool:
        symbol = self.doc.risk.benchmark.get("symbol") if self.doc.risk else None
        return bool(symbol and p.source_url and symbol in p.source_url)

    @staticmethod
    def _remember(ids: list[str], source_id: str) -> None:
        if source_id not in ids:
            ids.append(source_id)

    def mark_used(self, section: SectionId, ids: list[str]) -> None:
        for e in self.entries.values():
            if e.source_id in ids and section not in e.used_in_sections:
                e.used_in_sections.append(section)

    def all(self) -> list[SourceEntry]:
        return sorted(self.entries.values(), key=lambda e: e.number)
