"""Kuratiertes Universum. Weitere Instrumente kommen über die Anbietersuche in die Datenbank."""

from app.marketdata.types import AssetClass, Instrument


def _us(
    symbol: str, name: str, sector: str, cls: AssetClass = AssetClass.STOCK, exchange: str = "NASDAQ"
) -> Instrument:
    """In den USA gehandelt: Kurse, Pflichtmeldungen und Bilanzzahlen sind dafür kostenlos erhältlich."""
    return Instrument(
        symbol=symbol,
        name=name,
        asset_class=cls,
        currency="USD",
        exchange=exchange,
        sector=sector,
        provider_symbols={"twelvedata": symbol, "fmp": symbol, "alphavantage": symbol},
    )


def _xetra(code: str, name: str, sector: str, cls: AssetClass = AssetClass.STOCK, sec: str | None = None) -> Instrument:
    """`sec`: Kürzel, unter dem die Firma zusätzlich an die US-Börsenaufsicht berichtet."""
    return Instrument(
        symbol=f"{code}.DE",
        name=name,
        asset_class=cls,
        currency="EUR",
        exchange="XETRA",
        sector=sector,
        provider_symbols={
            "twelvedata": f"{code}:XETR",
            "fmp": f"{code}.DE",
            "alphavantage": f"{code}.DEX",
            **({"sec": sec} if sec else {}),
        },
    )


def _crypto(code: str, name: str, coingecko_id: str) -> Instrument:
    return Instrument(
        symbol=f"{code}-EUR",
        name=name,
        asset_class=AssetClass.CRYPTO,
        currency="EUR",
        exchange="Binance",
        sector="Krypto",
        provider_symbols={"binance": f"{code}EUR", "coingecko": coingecko_id, "twelvedata": f"{code}/EUR"},
    )


def _fx(base: str, quote: str) -> Instrument:
    return Instrument(
        symbol=f"{base}-{quote}",
        name=f"{base} / {quote}",
        asset_class=AssetClass.FOREX,
        currency=quote,
        exchange="FX",
        sector="Devisen",
        provider_symbols={"twelvedata": f"{base}/{quote}", "frankfurter": f"{base}/{quote}"},
    )


UNIVERSE: dict[str, Instrument] = {
    i.symbol: i
    for i in [
        _us("AAPL", "Apple", "Technologie"),
        _us("MSFT", "Microsoft", "Technologie"),
        _us("NVDA", "NVIDIA", "Technologie"),
        _us("GOOGL", "Alphabet", "Kommunikation"),
        _us("AMZN", "Amazon", "Zyklischer Konsum"),
        _us("META", "Meta Platforms", "Kommunikation"),
        _us("TSLA", "Tesla", "Zyklischer Konsum"),
        _us("AVGO", "Broadcom", "Technologie"),
        _us("AMD", "AMD", "Technologie"),
        _us("ORCL", "Oracle", "Technologie", exchange="NYSE"),
        _us("CRM", "Salesforce", "Technologie", exchange="NYSE"),
        _us("ADBE", "Adobe", "Technologie"),
        _us("PLTR", "Palantir", "Technologie"),
        _us("NFLX", "Netflix", "Kommunikation"),
        _us("DIS", "Walt Disney", "Kommunikation", exchange="NYSE"),
        _us("JPM", "JPMorgan Chase", "Finanzen", exchange="NYSE"),
        _us("V", "Visa", "Finanzen", exchange="NYSE"),
        _us("MA", "Mastercard", "Finanzen", exchange="NYSE"),
        _us("BRK.B", "Berkshire Hathaway", "Finanzen", exchange="NYSE"),
        _us("GS", "Goldman Sachs", "Finanzen", exchange="NYSE"),
        _us("LLY", "Eli Lilly", "Gesundheit", exchange="NYSE"),
        _us("JNJ", "Johnson & Johnson", "Gesundheit", exchange="NYSE"),
        _us("UNH", "UnitedHealth", "Gesundheit", exchange="NYSE"),
        _us("PFE", "Pfizer", "Gesundheit", exchange="NYSE"),
        _us("COST", "Costco", "Basiskonsum"),
        _us("WMT", "Walmart", "Basiskonsum"),
        _us("KO", "Coca-Cola", "Basiskonsum", exchange="NYSE"),
        _us("PG", "Procter & Gamble", "Basiskonsum", exchange="NYSE"),
        _us("MCD", "McDonald's", "Zyklischer Konsum", exchange="NYSE"),
        _us("NKE", "Nike", "Zyklischer Konsum", exchange="NYSE"),
        _us("CAT", "Caterpillar", "Industrie", exchange="NYSE"),
        _us("BA", "Boeing", "Industrie", exchange="NYSE"),
        _us("XOM", "Exxon Mobil", "Energie", exchange="NYSE"),
        _us("CVX", "Chevron", "Energie", exchange="NYSE"),
        # Schweizer und deutsche Firmen mit Notierung in den USA
        _us("NVS", "Novartis (New York)", "Gesundheit", exchange="NYSE"),
        _us("UBS", "UBS (New York)", "Finanzen", exchange="NYSE"),
        _us("ALC", "Alcon (New York)", "Gesundheit", exchange="NYSE"),
        _us("LOGI", "Logitech (New York)", "Technologie"),
        _us("ONON", "On Holding (New York)", "Zyklischer Konsum", exchange="NYSE"),
        _us("SAP", "SAP (New York)", "Technologie", exchange="NYSE"),
        _us("DB", "Deutsche Bank (New York)", "Finanzen", exchange="NYSE"),
        _us("BNTX", "BioNTech (New York)", "Gesundheit"),
        _xetra("SAP", "SAP", "Technologie", sec="SAP"),
        _xetra("SIE", "Siemens", "Industrie"),
        _xetra("ALV", "Allianz", "Finanzen"),
        _xetra("VWCE", "Vanguard FTSE All-World UCITS", "Welt", AssetClass.ETF),
        _xetra("EUNL", "iShares Core MSCI World UCITS", "Welt", AssetClass.ETF),
        _xetra("SXR8", "iShares Core S&P 500 UCITS", "USA", AssetClass.ETF),
        _us("SPY", "SPDR S&P 500", "USA", AssetClass.ETF, "NYSE Arca"),
        _us("QQQ", "Invesco QQQ (Nasdaq 100)", "USA", AssetClass.ETF),
        _us("VT", "Vanguard Total World (New York)", "Welt", AssetClass.ETF, "NYSE Arca"),
        _us("GLD", "SPDR Gold Shares", "Rohstoffe", AssetClass.ETF, "NYSE Arca"),
        _crypto("BTC", "Bitcoin", "bitcoin"),
        _crypto("ETH", "Ethereum", "ethereum"),
        _crypto("SOL", "Solana", "solana"),
        _crypto("XRP", "XRP", "ripple"),
        _crypto("BNB", "BNB", "binancecoin"),
        _crypto("ADA", "Cardano", "cardano"),
        _crypto("DOGE", "Dogecoin", "dogecoin"),
        _fx("EUR", "USD"),
        _fx("EUR", "CHF"),
        _fx("EUR", "GBP"),
        _fx("EUR", "JPY"),
        _fx("GBP", "USD"),
        _fx("USD", "JPY"),
        _fx("USD", "CHF"),
    ]
}

DEFAULT_WATCHLIST = ["VWCE.DE", "AAPL", "NVDA", "SAP.DE", "BTC-EUR", "ETH-EUR", "EUR-USD"]
