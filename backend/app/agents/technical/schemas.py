"""Technical agent input and output models."""

from __future__ import annotations

from datetime import date
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.agents.common.schemas import AgentInputBase, AgentOutputBase, Provenance


class Bar(BaseModel):
    """A validated daily bar (Module 2). Only rows with a valid close are passed in."""

    date: date
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float = Field(gt=0)
    volume: float | None = None


def _periods(values: list[int], lo: int, hi: int, name: str) -> list[int]:
    if not values or len(values) > 6:
        raise ValueError(f"{name} needs 1 to 6 periods")
    for v in values:
        if not lo <= v <= hi:
            raise ValueError(f"{name} periods must be between {lo} and {hi}")
    return sorted(set(values))


class TechnicalConfig(BaseModel):
    """User-overridable parameters, each within bounds."""

    model_config = ConfigDict(extra="forbid")

    sma_periods: list[int] = Field(default_factory=lambda: [5, 20, 50, 200])
    ema_periods: list[int] = Field(default_factory=lambda: [12, 20, 26, 50])
    rsi_period: int = Field(default=14, ge=2, le=50)
    macd_fast: int = Field(default=12, ge=2, le=50)
    macd_slow: int = Field(default=26, ge=3, le=100)
    macd_signal: int = Field(default=9, ge=2, le=50)
    volatility_windows: list[int] = Field(default_factory=lambda: [20, 60])
    trend_window: int = Field(default=50, ge=20, le=200)
    trend_short_window: int = Field(default=20, ge=5, le=100)
    overbought: float = Field(default=70.0, ge=50, le=95)
    oversold: float = Field(default=30.0, ge=5, le=50)
    volatility_regime_band_pct: float = Field(default=10.0, ge=0, le=50)

    @field_validator("sma_periods")
    @classmethod
    def _sma(cls, v: list[int]) -> list[int]:
        return _periods(v, 2, 250, "sma_periods")

    @field_validator("ema_periods")
    @classmethod
    def _ema(cls, v: list[int]) -> list[int]:
        return _periods(v, 2, 250, "ema_periods")

    @field_validator("volatility_windows")
    @classmethod
    def _hv(cls, v: list[int]) -> list[int]:
        return _periods(v, 5, 252, "volatility_windows")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.macd_fast >= self.macd_slow:
            raise ValueError("macd_fast must be smaller than macd_slow")
        if self.oversold >= self.overbought:
            raise ValueError("oversold must be below overbought")
        if self.trend_short_window >= self.trend_window:
            raise ValueError("trend_short_window must be smaller than trend_window")
        return self


class TechnicalInput(AgentInputBase):
    bars: list[Bar]
    config: TechnicalConfig = Field(default_factory=TechnicalConfig)
    # Indicators use all bars (warm-up); charts, crossovers and conditions cover bars from here.
    display_from: date | None = None
    currency: str
    provenance: list[Provenance] = Field(default_factory=list)


# ------------------------------------------------------------------ output


class ChartMarker(BaseModel):
    date: date
    kind: str  # macd_bullish | macd_bearish | golden_cross | death_cross
    panel: Literal["price", "macd"]
    value: float | None
    label: str


class ChartData(BaseModel):
    dates: list[date]
    series: dict[str, list[float | None]]  # close, volume, sma_20, ema_12, rsi, macd_line, ...
    markers: list[ChartMarker] = Field(default_factory=list)
    rsi_bands: dict[str, float] = Field(default_factory=dict)
    units: dict[str, str] = Field(default_factory=dict)


class MethodologyEntry(BaseModel):
    indicator: str
    formula: str
    period: str
    notes: str | None = None


class CrossoverOut(BaseModel):
    date: date
    kind: str
    sessions_ago: int


class TechnicalOutput(AgentOutputBase):
    trend: str | None = None
    macd_crossovers: list[CrossoverOut] = Field(default_factory=list)
    chart_data: ChartData | None = None
    methodology: list[MethodologyEntry] = Field(default_factory=list)
    config: TechnicalConfig | None = None
