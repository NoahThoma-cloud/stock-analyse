"""US-Börsenaufsicht SEC (EDGAR) – Pflichtmeldungen, Berichtstermine und Bilanzzahlen, kostenlos und ohne Schlüssel.

Die Einordnung auf Deutsch folgt der amtlichen Nummerierung der Meldepunkte im Formular 8-K, nicht einer Vermutung
über den Inhalt. Maximal 10 Abrufe pro Sekunde sind erlaubt; Atlas bleibt weit darunter.
"""

import asyncio
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from app.cache import Cache
from app.marketdata.http import get_json, num
from app.marketdata.types import (
    AssetClass,
    Capability,
    CompanyEvents,
    DataUnavailable,
    FundamentalMetric,
    Fundamentals,
    Instrument,
    NewsItem,
    Provider,
)

# Meldepunkt → (Thema, Überschrift, Einordnung). Reihenfolge = Vorrang, wenn eine Meldung mehrere Punkte hat.
ITEMS: dict[str, tuple[str, str, str]] = {
    "1.03": ("distress", "Insolvenz oder Zwangsverwaltung", "Aktionäre gehen in solchen Verfahren oft leer aus."),
    "4.02": (
        "distress",
        "Frühere Abschlüsse nicht verlässlich",
        "Veröffentlichte Zahlen müssen korrigiert werden. Das kostet meist Vertrauen und Kurs.",
    ),
    "2.02": (
        "earnings",
        "Quartalsergebnis veröffentlicht",
        "Der Kurs reagiert oft stark. Entscheidend sind Abweichungen von den Erwartungen und der Ausblick.",
    ),
    "2.01": ("merger", "Kauf oder Verkauf eines Unternehmensteils abgeschlossen", "Umsatz und Schulden ändern sich."),
    "5.01": ("merger", "Kontrolle über das Unternehmen wechselt", "Prüfe, ob ein Angebot für deine Aktien besteht."),
    "3.01": (
        "listing",
        "Änderung an der Börsennotierung",
        "Dahinter steckt ein Börsenwechsel, das Ende der Notierung oder eine verletzte Regel. Lies die Meldung.",
    ),
    "1.05": ("incident", "Wesentlicher Cybervorfall", "Folgekosten stehen am Anfang selten fest."),
    "5.02": (
        "leadership",
        "Wechsel in Vorstand oder Verwaltungsrat",
        "Ein unerwarteter Abgang an der Spitze wiegt schwerer als eine geplante Nachfolge.",
    ),
    "2.06": ("charge", "Größere Abschreibung", "Ein Vermögenswert ist weniger wert als bisher bilanziert."),
    "2.05": ("charge", "Umbau mit Kosten für Stellen oder Standorte", "Kurzfristig teuer, soll später sparen."),
    "2.04": ("distress", "Schulden vorzeitig fällig", "Ein Auslöser im Kreditvertrag wurde erreicht."),
    "1.01": ("contract", "Wesentlicher Vertrag geschlossen", "Das kann ein Großauftrag, Kredit oder Zukauf sein."),
    "1.02": ("contract", "Wesentlicher Vertrag beendet", "Prüfe, welcher Umsatz davon abhängt."),
    "3.02": ("dilution", "Neue Aktien ausgegeben", "Dein Anteil am Unternehmen kann dadurch kleiner werden."),
    "2.03": ("debt", "Neue Schulden aufgenommen", "Wichtig sind Höhe, Zins und Verwendungszweck."),
    "3.03": ("rights", "Rechte der Aktionäre geändert", "Lies nach, was sich für deine Aktien ändert."),
    "4.01": ("audit", "Wechsel der Wirtschaftsprüfer", "Auffällig, wenn es Streit über die Bilanz gab."),
    "7.01": ("statement", "Mitteilung an Investoren", "Oft eine Präsentation oder ein Ausblick."),
    "8.01": ("statement", "Weitere Mitteilung des Unternehmens", "Inhalt steht im Dokument der SEC."),
    "5.03": ("rights", "Satzung geändert", "Dahinter kann auch ein Aktiensplit stehen."),
    "5.07": ("statement", "Ergebnis der Hauptversammlung", "Abstimmungen der Aktionäre, selten kursbewegend."),
}
FORMS: dict[str, tuple[str, str, str]] = {
    "10-Q": ("report", "Quartalsbericht eingereicht", "Die ausführlichen Zahlen zum bereits gemeldeten Quartal."),
    "10-K": ("report", "Jahresbericht eingereicht", "Geprüfte Zahlen und Risiken für das ganze Geschäftsjahr."),
    "20-F": ("report", "Jahresbericht eingereicht", "Geprüfte Zahlen und Risiken für das ganze Geschäftsjahr."),
    "40-F": ("report", "Jahresbericht eingereicht", "Geprüfte Zahlen und Risiken für das ganze Geschäftsjahr."),
    "6-K": ("statement", "Mitteilung des Unternehmens", "Inhalt steht im Dokument der SEC."),
    "SC TO-T": ("merger", "Übernahmeangebot", "Es gibt ein Angebot für die Aktien. Beachte die Frist."),
    "SC 13D": ("stake", "Neuer Großaktionär mit Einfluss", "Jemand hält über 5 % und will mitreden."),
    "SCHEDULE 13D": ("stake", "Neuer Großaktionär mit Einfluss", "Jemand hält über 5 % und will mitreden."),
    "S-4": (
        "merger",
        "Unterlagen zu einer Fusion",
        "Aktien sollen im Rahmen eines Zusammenschlusses getauscht werden.",
    ),
    "NT 10-Q": ("distress", "Quartalsbericht verspätet sich", "Eine verspätete Bilanz ist ein Warnzeichen."),
    "NT 10-K": ("distress", "Jahresbericht verspätet sich", "Eine verspätete Bilanz ist ein Warnzeichen."),
}
INSIDER = ("4", "144")
# Feste Nummern der Firmen bei der SEC, am 22.12.2026 einzeln geprüft. Das amtliche Verzeichnis liegt auf
# www.sec.gov und verlangt eine Kontaktadresse; die Meldungen auf data.sec.gov sind ohne abrufbar.
CIKS = {
    "AAPL": 320193, "MSFT": 789019, "NVDA": 1045810, "GOOGL": 1652044, "AMZN": 1018724, "META": 1326801,
    "TSLA": 1318605, "AVGO": 1730168, "AMD": 2488, "ORCL": 1341439, "CRM": 1108524, "ADBE": 796343, "PLTR": 1321655,
    "NFLX": 1065280, "DIS": 1744489, "JPM": 19617, "V": 1403161, "MA": 1141391, "BRK-B": 1067983, "GS": 886982,
    "LLY": 59478, "JNJ": 200406, "UNH": 731766, "PFE": 78003, "COST": 909832, "WMT": 104169, "KO": 21344, "PG": 80424,
    "MCD": 63908, "NKE": 320187, "CAT": 18230, "BA": 12927, "XOM": 2115436, "CVX": 93410, "NVS": 1114448,
    "UBS": 1610520, "ALC": 1167379, "LOGI": 1032975, "ONON": 1858985, "SAP": 1000184, "DB": 1159508, "BNTX": 1776985,
}  # fmt: skip
QUARTER_ENDS = ((3, 31), (6, 30), (9, 30), (12, 31))
STALE_REPORT = timedelta(days=500)
"""Jahresberichte erscheinen bis zu vier Monate nach Jahresende. Ältere Zahlen wären irreführend."""
LOOKBACK = timedelta(days=120)

REVENUE = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "RevenuesNetOfInterestExpense",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "Revenue",
    "RevenueFromSaleOfGoods",
)
PROFIT = ("NetIncomeLoss", "ProfitLoss")
FOR_SHARES = ("NetIncomeLossAvailableToCommonStockholdersDiluted", "NetIncomeLossAvailableToCommonStockholdersBasic")
SHARES = (
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingDiluted",
    "AdjustedWeightedAverageShares",
)
OPERATING = ("OperatingIncomeLoss", "ProfitLossFromOperatingActivities")
CASHFLOW = ("NetCashProvidedByUsedInOperatingActivities", "CashFlowsFromUsedInOperatingActivities")
CAPEX = (
    "PaymentsToAcquirePropertyPlantAndEquipment",
    "PaymentsToAcquireProductiveAssets",
    "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
)
DIVIDEND = ("CommonStockDividendsPerShareDeclared", "CommonStockDividendsPerShareCashPaid")


@dataclass(frozen=True)
class Filing:
    form: str
    items: list[str]
    filed: date
    event: date
    accepted: datetime
    url: str

    @property
    def results(self) -> bool:
        """Quartalszahlen: Punkt 2.02, bei ausländischen Firmen ein 6-K mit einem Quartalsende als Stichtag."""
        quarter = (self.event.month, self.event.day) in QUARTER_ENDS and 5 <= (self.filed - self.event).days <= 75
        return "2.02" in self.items or (self.form == "6-K" and quarter)


@dataclass(frozen=True)
class Period:
    start: date | None
    end: date
    value: float

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1 if self.start else 0


class SecProvider(Provider):
    name = "sec"
    label = "US-Börsenaufsicht SEC"
    news_ttl = 900

    def __init__(self, client: httpx.AsyncClient, cache: Cache, contact: str | None) -> None:
        self.client, self.cache = client, cache
        who = f"; {contact}" if contact else ""
        self.headers = {"User-Agent": f"Atlas/1.0 (self-hosted personal dashboard{who})"}
        self.identified = bool(contact)
        self._ciks: dict[str, int] = {}
        self._gate = asyncio.Lock()
        self._last = 0.0

    @staticmethod
    def ticker(inst: Instrument) -> str | None:
        if inst.asset_class is not AssetClass.STOCK:
            return None
        return inst.at("sec") or (inst.symbol if inst.currency == "USD" else None)

    def supports(self, inst: Instrument, cap: Capability) -> bool:
        return self.ticker(inst) is not None and cap in (Capability.NEWS, Capability.EVENTS, Capability.FUNDAMENTALS)

    async def _get(self, url: str) -> Any:
        async with self._gate:
            await asyncio.sleep(max(0.0, self._last + 0.15 - time.monotonic()))
            self._last = time.monotonic()
        return await get_json(self.client, self.label, url, headers=self.headers)

    async def _cik(self, inst: Instrument) -> int:
        code = (self.ticker(inst) or "").replace(".", "-")
        if self.identified and not self._ciks:
            hit = await self.cache.get("sec:ciks")
            if hit and hit[1] < 7 * 86400:
                self._ciks = hit[0]
            else:
                rows = await self._get("https://www.sec.gov/files/company_tickers.json")
                self._ciks = {r["ticker"]: int(r["cik_str"]) for r in rows.values()}
                await self.cache.put("sec:ciks", self._ciks, 30 * 86400)
        cik = self._ciks.get(code) or CIKS.get(code)
        if cik is None:
            hint = "" if self.identified else " Für weitere US-Firmen trage SEC_CONTACT in die Datei .env ein."
            raise DataUnavailable(f"Zu {inst.name} sind keine Meldungen der US-Börsenaufsicht hinterlegt.{hint}")
        return cik

    async def filings(self, inst: Instrument) -> list[Filing]:
        cik = await self._cik(inst)
        key = f"sec:filings:{cik}"
        if (hit := await self.cache.get(key)) and hit[1] < self.news_ttl:
            recent = hit[0]
        else:
            data = await self._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
            if (self.ticker(inst) or "").replace(".", "-") not in (data.get("tickers") or []):
                # Nach einem Umbau meldet eine neue Gesellschaft. Alte Meldungen als aktuell zu zeigen wäre falsch.
                raise DataUnavailable(f"Die SEC führt {inst.name} inzwischen unter einer anderen Nummer.")
            names = ("form", "items", "filingDate", "reportDate", "acceptanceDateTime", "accessionNumber")
            recent = {n: data["filings"]["recent"][n] for n in (*names, "primaryDocument")}
            await self.cache.put(key, recent, 86400)
        out = []
        for i, form in enumerate(recent["form"]):
            filed = date.fromisoformat(recent["filingDate"][i])
            folder = recent["accessionNumber"][i].replace("-", "")
            out.append(
                Filing(
                    form=form,
                    items=[x.strip() for x in (recent["items"][i] or "").split(",") if x.strip()],
                    filed=filed,
                    event=date.fromisoformat(recent["reportDate"][i]) if recent["reportDate"][i] else filed,
                    accepted=datetime.fromisoformat(recent["acceptanceDateTime"][i]).astimezone(UTC),
                    url=f"https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{recent['primaryDocument'][i]}",
                )
            )
        return out

    async def news(self, inst: Instrument | None, limit: int) -> list[NewsItem]:
        if inst is None:
            return []
        now = datetime.now(UTC)
        recent = [f for f in await self.filings(inst) if now - LOOKBACK < f.accepted <= now]
        out: list[NewsItem] = []
        reported: list[date] = []
        for f in recent:
            if f.form == "6-K" and f.results:
                # Zum gleichen Quartal reichen Firmen oft mehrere Dokumente ein; eine Meldung genügt.
                if f.event in reported:
                    continue
                reported.append(f.event)
            if item := _describe(inst, f, self.label):
                out.append(item)
        insider = [f for f in recent if f.form.removesuffix("/A") in INSIDER and now - f.accepted < timedelta(days=14)]
        if insider:
            n = len(insider)
            out.append(
                NewsItem(
                    title=f"{inst.name}: {n} Insidermeldung{'en' if n > 1 else ''} in den letzten 14 Tagen",
                    url=insider[0].url,
                    source=f"{self.label}, Formular {insider[0].form}",
                    published_at=insider[0].accepted,
                    symbols=[inst.symbol],
                    official=True,
                    topic="insider",
                    note="Führungskräfte haben Aktien gekauft, verkauft oder als Lohn erhalten. Oft ist es Routine.",
                )
            )
        return sorted(out, key=lambda n: n.published_at, reverse=True)[:limit]

    async def events(self, inst: Instrument) -> CompanyEvents:
        reports: list[date] = []
        for f in await self.filings(inst):
            day = f.event if f.form == "8-K" else f.filed
            if f.results and (not reports or (reports[-1] - day).days > 20):
                reports.append(day)
        if not reports or datetime.now(UTC).date() - reports[0] > timedelta(days=200):
            raise DataUnavailable("Für dieses Unternehmen nennt die SEC keine Berichtstermine.")
        return estimate(inst.symbol, reports, datetime.now(UTC).date(), self.label)

    async def fundamentals(self, inst: Instrument) -> Fundamentals:
        cik = await self._cik(inst)
        data = await self._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
        metrics, until = await asyncio.to_thread(summarize, data.get("facts") or {})
        if not metrics or until is None:
            raise DataUnavailable(f"Die SEC führt keine auswertbaren Bilanzzahlen zu {inst.name}.")
        if datetime.now(UTC).date() - until > STALE_REPORT:
            raise DataUnavailable(f"Die letzten Bilanzzahlen zu {inst.name} bei der SEC sind vom {until:%d.%m.%Y}.")
        if inst.sector == "Finanzen":
            # Bei Banken gehören Einlagen und Kredite zum Cashflow, die Zahl sagt nichts über freie Mittel.
            metrics = [m for m in metrics if m.key != "fcf"]
        return Fundamentals(
            symbol=inst.symbol,
            name=inst.name,
            sector=inst.sector,
            metrics=metrics,
            source=self.label,
            as_of=datetime(until.year, until.month, until.day, tzinfo=UTC),
        )


def _describe(inst: Instrument, f: Filing, label: str) -> NewsItem | None:
    form = f.form.removesuffix("/A")
    if form == "8-K":
        known = [i for i in ITEMS if i in f.items]
        if not known:
            return None
        topic, headline, note = ITEMS[known[0]]
        rest = [ITEMS[i][1] for i in known[1:]]
    elif form == "6-K" and f.results:
        (topic, headline, note), rest = ITEMS["2.02"], []
    elif form in FORMS:
        (topic, headline, note), rest = FORMS[form], []
    else:
        return None
    return NewsItem(
        title=f"{inst.name}: {headline}" + (" (Korrektur)" if f.form.endswith("/A") else ""),
        url=f.url,
        summary=f"Außerdem gemeldet: {', '.join(rest)}." if rest else None,
        source=f"{label}, Formular {f.form}",
        published_at=f.accepted,
        symbols=[inst.symbol],
        official=True,
        topic=topic,
        note=note,
    )


def estimate(symbol: str, reports: list[date], today: date, source: str) -> CompanyEvents:
    """Nächster Termin = Vorjahrestermin plus 52 Wochen, denn Firmen berichten meist am gleichen Wochentag."""
    last = reports[0]
    ahead = sorted(day for r in reports[:6] if (day := r + timedelta(weeks=52)) >= today and (day - last).days > 45)
    nearest = ahead[0] if ahead and (ahead[0] - today).days < 140 else None
    return CompanyEvents(
        symbol=symbol,
        last_report=last,
        next_report=nearest,
        estimated=True,
        basis=f"geschätzt nach dem Termin vom {nearest - timedelta(weeks=52):%d.%m.%Y}" if nearest else None,
        source=source,
    )


# --- Bilanzzahlen ---------------------------------------------------------------------


def _periods(facts: dict[str, Any], tags: Iterable[str], unit: re.Pattern[str]) -> tuple[list[Period], str]:
    """Zeitreihe des Merkmals mit dem neuesten Stand; spätere Einreichungen ersetzen frühere."""
    best: tuple[list[Period], str] = ([], "")
    for tag in tags:
        for space in ("us-gaap", "ifrs-full"):
            for name, rows in ((facts.get(space) or {}).get(tag) or {}).get("units", {}).items():
                if not unit.fullmatch(name):
                    continue
                found: dict[tuple[date | None, date], tuple[str, float]] = {}
                for r in rows:
                    value = num(r.get("val"))
                    if value is None:
                        continue
                    key = (date.fromisoformat(r["start"]) if r.get("start") else None, date.fromisoformat(r["end"]))
                    if key not in found or r.get("filed", "") >= found[key][0]:
                        found[key] = (r.get("filed", ""), value)
                periods = sorted((Period(k[0], k[1], v) for k, (_, v) in found.items()), key=lambda p: (p.end, p.days))
                if periods and (not best[0] or periods[-1].end > best[0][-1].end):
                    best = (periods, name)
    return best


def _near(a: date, b: date, days: int = 10) -> bool:
    return abs((a - b).days) <= days


def trailing(periods: list[Period]) -> Period | None:
    """Letzte zwölf Monate = Geschäftsjahr + laufendes Jahr − gleicher Zeitraum im Vorjahr."""
    years = [p for p in periods if 350 <= p.days <= 380]
    if not years:
        return None
    year = years[-1]
    current = [p for p in periods if p.start and p.end > year.end and _near(p.start, year.end + timedelta(days=1), 7)]
    if not current:
        return year
    now = max(current, key=lambda p: p.end)
    before = [p for p in periods if _near(p.end, now.end - timedelta(days=365)) and abs(p.days - now.days) <= 10]
    return Period(None, now.end, year.value + now.value - before[-1].value) if before else year


def _yearly_dividend(periods: list[Period]) -> Period | None:
    """Manche Firmen melden auch fürs ganze Jahr nur den Betrag eines Quartals (z. B. Visa). Dann zählt er viermal."""
    paid = trailing(periods)
    quarters = [p for p in periods if 80 <= p.days <= 100]
    if paid and paid.value > 0 and quarters and _near(quarters[-1].end, paid.end, 100):
        same = [q for q in quarters if (paid.end - q.end).days < 360 and abs(q.value - paid.value) < 1e-9]
        if len(same) >= 2:
            return Period(paid.start, paid.end, paid.value * 4)
    return paid


def _growth(periods: list[Period]) -> tuple[float, str] | None:
    """Letztes Quartal gegen Vorjahresquartal; ist das Geschäftsjahr aktueller, zählt das Jahr."""
    for low, high, label in ((80, 100, "letztes Quartal"), (350, 380, "Geschäftsjahr")):
        rows = [p for p in periods if low <= p.days <= high]
        if not rows or (low == 80 and rows[-1].end < periods[-1].end):
            continue
        before = [p for p in rows if _near(p.end, rows[-1].end - timedelta(days=365))]
        if before and before[-1].value > 0:
            return rows[-1].value / before[-1].value - 1, label
    return None


def summarize(facts: dict[str, Any]) -> tuple[list[FundamentalMetric], date | None]:
    money, shares, per_share = re.compile(r"[A-Z]{3}"), re.compile(r"shares"), re.compile(r"[A-Z]{3}/shares")
    revenue, currency = _periods(facts, REVENUE, money)
    profit, profit_currency = _periods(facts, PROFIT, money)
    if not profit:
        return [], None
    currency = currency or profit_currency
    out: list[FundamentalMetric] = []

    def add(key: str, label: str, value: float | None, unit: str | None = None) -> None:
        if value is not None:
            out.append(FundamentalMetric(key=key, label=label, value=value, unit=unit))

    sales, earned = trailing(revenue), trailing(profit)
    same = sales is not None and earned is not None and _near(sales.end, earned.end, 7) and sales.value > 0
    add("revenue", "Umsatz (12 Monate)", sales.value if sales else None, currency)
    if grown := _growth(revenue):
        add("growth", f"Umsatzwachstum ({grown[1]})", grown[0], "ratio")
    add("profit", "Gewinn (12 Monate)", earned.value if earned else None, currency)
    if same and sales and earned:
        add("margin", "Nettomarge", earned.value / sales.value, "ratio")
        operating = trailing(_periods(facts, OPERATING, money)[0])
        if operating and _near(operating.end, sales.end, 7):
            add("operating", "Operative Marge", operating.value / sales.value, "ratio")
    count = _periods(facts, SHARES, shares)[0]
    if count and earned:
        base = trailing(_periods(facts, FOR_SHARES, money)[0])
        numerator = base if base and _near(base.end, earned.end, 7) else earned
        # Mit der neuesten Aktienzahl gerechnet, damit ein Aktiensplit das Ergebnis nicht verfälscht.
        if count[-1].value > 0 and (earned.end - count[-1].end).days < 100:
            add("eps", "Gewinn je Aktie (12 Monate)", numerator.value / count[-1].value, currency)
            add("shares", "Aktien (verwässert)", count[-1].value)
    cash, capex = trailing(_periods(facts, CASHFLOW, money)[0]), trailing(_periods(facts, CAPEX, money)[0])
    if cash and capex and _near(cash.end, capex.end, 7):
        add("fcf", "Freier Cashflow (12 Monate)", cash.value - capex.value, currency)
    dividend, _ = _periods(facts, DIVIDEND, per_share)
    if (paid := _yearly_dividend(dividend)) and earned and (earned.end - paid.end).days < 200:
        add("dividend", "Dividende je Aktie (12 Monate)", paid.value, currency)
    equity, assets = _periods(facts, ("StockholdersEquity", "Equity"), money)[0], _periods(facts, ("Assets",), money)[0]
    if equity and assets and equity[-1].end == assets[-1].end and assets[-1].value > 0:
        add("equity", "Eigenkapitalquote", equity[-1].value / assets[-1].value, "ratio")
    return out, earned.end if earned else profit[-1].end
