"""Kuratiertes Universum. Weitere Instrumente kommen über die Anbietersuche in die Datenbank."""

from app.marketdata.types import AssetClass, Instrument


def _us(
    symbol: str, name: str, sector: str, cls: AssetClass = AssetClass.STOCK, exchange: str = "NASDAQ"
) -> Instrument:
    return Instrument(
        symbol=symbol,
        name=name,
        asset_class=cls,
        currency="USD",
        exchange=exchange,
        sector=sector,
        provider_symbols={"twelvedata": symbol, "fmp": symbol, "alphavantage": symbol},
    )


def _xetra(code: str, name: str, sector: str, cls: AssetClass = AssetClass.STOCK) -> Instrument:
    return Instrument(
        symbol=f"{code}.DE",
        name=name,
        asset_class=cls,
        currency="EUR",
        exchange="XETRA",
        sector=sector,
        provider_symbols={"twelvedata": f"{code}:XETR", "fmp": f"{code}.DE", "alphavantage": f"{code}.DEX"},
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
        _us("JPM", "JPMorgan Chase", "Finanzen", exchange="NYSE"),
        _us("JNJ", "Johnson & Johnson", "Gesundheit", exchange="NYSE"),
        _us("XOM", "Exxon Mobil", "Energie", exchange="NYSE"),
        _xetra("SAP", "SAP", "Technologie"),
        _xetra("SIE", "Siemens", "Industrie"),
        _xetra("ALV", "Allianz", "Finanzen"),
        _xetra("VWCE", "Vanguard FTSE All-World UCITS", "Welt", AssetClass.ETF),
        _xetra("EUNL", "iShares Core MSCI World UCITS", "Welt", AssetClass.ETF),
        _xetra("SXR8", "iShares Core S&P 500 UCITS", "USA", AssetClass.ETF),
        _us("SPY", "SPDR S&P 500", "USA", AssetClass.ETF, "NYSE Arca"),
        _us("QQQ", "Invesco QQQ (Nasdaq 100)", "USA", AssetClass.ETF),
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
