from pathlib import Path

from app.core.markets import Exchange
from app.services.listings import (
    _clean_us_name,
    discover_listing_files,
    parse_bse_scrips,
    parse_nasdaq_listed,
    parse_nse_equity_list,
    parse_other_listed,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "listings"


def test_nse_equity_list() -> None:
    rows = {r.symbol: r for r in parse_nse_equity_list(FIXTURES / "EQUITY_L.csv")}
    assert rows["INFY"].name == "Infosys Limited"
    assert rows["INFY"].isin == "INE009A01021"
    assert rows["INFY"].exchange == Exchange.NSE


def test_bse_scrip_list() -> None:
    rows = {r.symbol: r for r in parse_bse_scrips(FIXTURES / "bse_scrips.csv")}
    assert rows["TCS"].name == "Tata Consultancy Services Limited"
    assert rows["TCS"].exchange == Exchange.BSE
    assert rows["TCS"].industry is None  # blank in the file -> None, never guessed


def test_nasdaq_listed_skips_footer_and_cleans_names() -> None:
    rows = {r.symbol: r for r in parse_nasdaq_listed(FIXTURES / "nasdaqlisted.txt")}
    assert rows["AAPL"].name == "Apple Inc."
    assert rows["MSFT"].name == "Microsoft Corporation"
    assert not any(s.startswith("FILE") for s in rows)


def test_other_listed_keeps_only_nyse() -> None:
    rows = {r.symbol: r for r in parse_other_listed(FIXTURES / "otherlisted.txt")}
    assert rows["INFY"].exchange == Exchange.NYSE
    assert rows["INFY"].name == "Infosys Limited American Depositary Shares"
    assert rows["IBM"].name == "International Business Machines Corporation"


def test_clean_us_name() -> None:
    assert _clean_us_name("Alcoa Corporation Common Stock ") == "Alcoa Corporation"
    assert _clean_us_name("Foo Corp - Class A Common Stock") == "Foo Corp"


def test_discover_reads_meta_sidecars() -> None:
    files = {f.source: f for f in discover_listing_files(FIXTURES)}
    assert set(files) == {
        "nse_equity_list",
        "bse_scrip_list",
        "nasdaqtrader_nasdaqlisted",
        "nasdaqtrader_otherlisted",
    }
    nse = files["nse_equity_list"]
    assert nse.retrieved_at.tzinfo is not None
    assert nse.source_url and "nseindia" in nse.source_url
