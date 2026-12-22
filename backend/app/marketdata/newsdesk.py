"""Nachrichten ordnen: Thema erkennen, Doppelte zusammenfassen, Bedeutung nach festen, sichtbaren Regeln bewerten.

Keine KI und keine Prognose: Die Punktzahl sagt, wie oft Meldungen dieser Art Kurse bewegen, nicht wohin.
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.marketdata.types import AssetClass, Instrument, NewsItem


@dataclass(frozen=True)
class Topic:
    label: str
    weight: int
    note: str | None = None
    words: str | None = None
    """Suchmuster für Überschriften auf Deutsch und Englisch; ohne Muster setzt nur der Anbieter das Thema."""


# Automatisch erzeugte Kursseiten und Werbung: keine Nachricht, wird weggelassen.
NOISE = re.compile(
    r"aktie news:|so viel (gewinn|verlust|hätte)|aktie .*\|.*\||orderbuch|times and sales|aktienkurs\b|chartanalyse"
    r"|\|\s*[a-z]{2}[a-z0-9]{9}\d\b|kurs, kennzahlen|enforcement action|former employee"
    r"|aktie: (kurs (gibt|erholt|steigt|fällt|legt)|gleichbleibend|(zweiter|dritter|vierter) tag|unverändert)"
    r"|depot eröffnen|geschenkt|hauptversammlung \||\b(am|zum) (\w+(vor|nach)?mittag|\w*abend|\w*morgen)\b"
    r"|[+-]?\d+,\d+ ?(%|prozent) (gestiegen|gefallen)|bei \d+,\d+ (euro|dollar|franken|usd|chf)",
    re.IGNORECASE,
)
# Reihenfolge = Vorrang bei mehreren Treffern.
TOPICS: dict[str, Topic] = {
    "opinion": Topic(
        "Meinung",
        15,
        "Einschätzung einer Redaktion, keine neue Tatsache.",
        r"jetzt (noch |lieber )?(kaufen|einsteigen|verkaufen|zugreifen)|kaufen oder|kaufen\?|einsteigen\?"
        r"|\bein(e)? (kauf|schnäppchen)\b|should you buy|\b(a|to) buy\b|buy (now|the dip|before)|better buy|stocks? to"
        r"|einstieg|lohnt sich|widerstand|momentum|tage-linie|\bgd ?\d+|& co\.:|wochenanalyse|trendwende|ausbruch|aktie prognose"
        r"|im (plus|minus)\b|aktienanalyse|buy or goodbye|weihnachts|millionär|millionaire|\bgründe\b"
        r"|reasons? (to|why)|prediction|where will .* be|if you('d)? invested",
    ),
    "distress": Topic(
        "Warnsignal",
        95,
        "Das kann die Existenz des Unternehmens oder deine Anteile gefährden.",
        r"insolven|bankrupt|chapter 11|pleite|gläubigerschutz|delist|bilanzskandal|zahlungsunfähig|going concern",
    ),
    "guidance": Topic(
        "Prognose",
        86,
        "Ein geänderter Ausblick bewegt Kurse oft mehr als das abgelaufene Quartal.",
        r"gewinnwarnung|umsatzwarnung|profit warning|(hebt|senkt|erhöht|kappt|streicht|bestätigt|kassiert).{0,40}"
        r"(prognose|ausblick|jahresziel)|(prognose|ausblick).{0,30}(gesenkt|angehoben|erhöht|gekappt|kassiert)"
        r"|(raises?|cuts?|lowers?|lifts?|slashes|withdraws).{0,40}(guidance|outlook|forecast)",
    ),
    "earnings": Topic(
        "Quartalszahlen",
        84,
        "Entscheidend sind Abweichungen von den Erwartungen und der Ausblick.",
        r"quartalszahlen|quartalsergebnis|quartalsgewinn|geschäftszahlen|jahreszahlen|halbjahreszahlen|quartal"
        r"|q[1-4]\b|earnings|quarterly results|(first|second|third|fourth)[- ]quarter|eps\b|umsatzsprung|gewinnsprung",
    ),
    "legal": Topic(
        "Recht und Behörden",
        70,
        "Wichtig sind mögliche Strafe, Dauer und ob das Geschäft eingeschränkt wird.",
        r"klage|verklagt|lawsuit|\bsue[sd]\b|kartell|antitrust|ermittlung|investigation|\bprobe\b|strafe|\bfine[sd]?\b"
        r"|millionenbuße|bußgeld|verbot|\bban(s|ned)?\b|zölle|tariff|exportkontroll|export (control|curb)|korruption"
        r"|urteil|court",
    ),
    "merger": Topic(
        "Übernahme",
        85,
        "Beim Übernahmeziel folgt der Kurs dem gebotenen Preis, beim Käufer gibt er oft erst einmal nach.",
        r"übernahme|übernimmt(?!.{0,40}(leitung|führung|amt|posten|chef|verantwortung))|fusion|zusammenschluss|\bmerger|acqui(re|sition)|takeover|buyout|to buy .{2,40} for \$"
        r"|abspaltung|spin-?off",
    ),
    "split": Topic(
        "Aktiensplit",
        80,
        "Stückzahl und Kurs ändern sich, der Wert deiner Position nicht.",
        r"aktiensplit|stock split|reverse split|\bsplit\b",
    ),
    "listing": Topic("Börsennotierung", 74),
    "incident": Topic(
        "Vorfall",
        72,
        "Folgekosten stehen am Anfang selten fest.",
        r"cyberangriff|hackerangriff|datenleck|data breach|cyberattack|rückruf|recall|explosion|großbrand|unglück",
    ),
    "leadership": Topic(
        "Führung",
        72,
        "Ein unerwarteter Abgang an der Spitze wiegt schwerer als eine geplante Nachfolge.",
        r"\b(ceo|cfo|chef|vorstandschef|konzernchef|finanzchef|chairman)\b.{0,50}(tritt|geht|verlässt|abgang|nachfolg|"
        r"wechsel|neuer|resign|step(s|ping) down|depart|retire|ousted)|(neuer|new|names?) .{0,20}\b(ceo|cfo|chef|konzernchef)\b"
        r"|rücktritt|führungswechsel",
    ),
    "trial": Topic(
        "Studie oder Zulassung",
        76,
        "Bei Pharmafirmen entscheidet das über künftige Umsätze.",
        r"zulassung|\bfda\b|\bema\b|studie\b.{0,40}(rückschlag|erfolg|ziel|verfehl|erreich|positiv|gescheitert|abgebrochen)"
        r"|(rückschlag|erfolg|verfehl|positiv).{0,40}studie\b|phase[- ](2|3|ii|iii)\b|(drug|clinical) trial",
    ),
    "dilution": Topic(
        "Kapitalerhöhung",
        70,
        "Dein Anteil am Unternehmen kann dadurch kleiner werden.",
        r"kapitalerhöhung|neue aktien|share offering|stock offering|wandelanleihe|convertible notes",
    ),
    "charge": Topic(
        "Umbau",
        64,
        "Kurzfristig teuer, soll später sparen.",
        r"stellenabbau|entlass|layoffs?|job cuts|restrukturier|restructur|abschreibung|write-?down|schließt werk",
    ),
    "stake": Topic(
        "Großaktionär", 62, "Ein großer Anteil kann Einfluss auf die Strategie bedeuten.", r"beteiligung|\bstake\b"
    ),
    "dividend": Topic(
        "Dividende oder Rückkauf",
        60,
        "Geld fließt an die Aktionäre zurück.",
        r"dividend|aktienrückkauf|buyback|share repurchase",
    ),
    "macro": Topic(
        "Zinsen und Konjunktur",
        62,
        "Betrifft fast alle Aktien, Anleihen und Wechselkurse zugleich.",
        r"leitzins|zinsentscheid|zinssenkung|zinserhöhung|interest rate|rate (cut|hike)|monetary policy|geldpolitik"
        r"|fomc|federal funds|inflation|arbeitsmarkt|jobs report|rezession|recession",
    ),
    "contract": Topic(
        "Auftrag oder Partnerschaft",
        56,
        "Prüfe, wie groß der Auftrag im Vergleich zum Umsatz ist.",
        r"großauftrag|auftrag|milliardendeal|\bdeal\b|partnerschaft|partnership|contract|kooperation|liefervertrag",
    ),
    "audit": Topic("Wirtschaftsprüfer", 55),
    "rating": Topic(
        "Analysten",
        46,
        "Eine Meinung von Analysten. Sie kann den Kurs kurzfristig bewegen.",
        r"kursziel|price target|analyst|hochgestuft|herabgestuft|abgestuft|upgrade|downgrade|overweight|outperform"
        r"|\brating\b|\| analyse$|sector perform|-votum|buy-analyse|bewertung: .*(buy|hold|sell|neutral)",
    ),
    "report": Topic("Geschäftsbericht", 52),
    "debt": Topic(
        "Schulden", 50, "Wichtig sind Höhe, Zins und Verwendungszweck.", r"anleihe|\bbonds?\b|kredit(linie)?\b"
    ),
    "rights": Topic("Aktionärsrechte", 50),
    "product": Topic(
        "Produkt",
        42,
        None,
        r"stellt .{0,60} vor|präsentiert|launch|unveil|neues? (modell|produkt|chip|iphone)|\breleases?\b",
    ),
    "statement": Topic("Mitteilung", 42),
    "insider": Topic("Insidergeschäft", 30, None, r"insider"),
    "general": Topic("Meldung", 34),
    "context": Topic("Umfeld", 22, "Handelt vor allem von anderen Firmen oder dem Markt."),
}
# Medien, die überwiegend Kommentare und Kursbeschreibungen veröffentlichen.
COMMENTARY = re.compile(
    r"börse express|aktiencheck|tikr|traders union|simply wall|beincrypto|boerse\.de|finanztrends|goldesel|der aktionär"
    r"|motley fool|zacks|it journal|admirals|financefeeds|sharedeals|wallstreet ?online|stock3|investing\.com|invezz"
    r"|börse global|ad hoc news|investor-verlag|broker-test|cryptoticker",
    re.IGNORECASE,
)
# Teile von Firmennamen, die zu einem anderen Unternehmen gehören.
OTHERS = {
    "SIE.DE": ("siemens energy", "healthineers"),
    "AAPL": ("apple hospitality",),
    "SAP": ("sapporo",),
}
# Diese Banken bewerten täglich andere Firmen. Solche Meldungen handeln nicht von der Bank selbst.
RATERS = frozenset({"UBS", "DB", "JPM", "GS"})
# Diese Themen passen auch zu ETFs, Rohstoffen und Kryptowährungen. Alle anderen setzen ein Unternehmen voraus.
GENERAL_TOPICS = frozenset({"opinion", "distress", "legal", "incident", "macro", "rating", "product"})
_SUBJECT = re.compile(r"([\w&.]+)[- ]aktien?\b", re.IGNORECASE)
_RULES = [(key, re.compile(t.words, re.IGNORECASE)) for key, t in TOPICS.items() if t.words]
IMPORTANT = 70
"""Ab hier gilt eine Meldung als wichtig und löst für gehaltene Werte einen Hinweis aus."""
ALIASES = {
    "GOOGL": ("google", "alphabet"),
    "META": ("meta", "facebook", "instagram"),
    "JPM": ("jpmorgan", "j.p. morgan"),
    "GS": ("goldman",),
    "DB": ("deutsche bank",),
    "LLY": ("lilly",),
    "XOM": ("exxon",),
    "NKE": ("nike",),
    "BRK.B": ("berkshire", "buffett"),
    "ONON": ("on holding", "on-aktie", "on running"),
    "SPY": ("s&p 500",),
    "QQQ": ("nasdaq",),
    "GLD": ("gold",),
    "DIS": ("disney",),
    "UNH": ("unitedhealth", "united health"),
}
_WORD = re.compile(r"[a-zäöüß0-9]{3,}")
_STOP = frozenset(
    re.findall(r"\w+", "der die das und für mit von aktie aktien the and for with stock shares inc nach auf bei")
)


def classify(title: str, company: bool = True) -> str:
    rules = ((key, rule) for key, rule in _RULES if company or key in GENERAL_TOPICS)
    return next((key for key, rule in rules if rule.search(title)), "general")


def names_of(inst: Instrument) -> tuple[str, ...]:
    if inst.symbol in ALIASES:
        return ALIASES[inst.symbol]
    first = re.split(r"[\s,(]", inst.name.lower())[0]
    return (first,) if len(first) > 2 else (inst.name.lower(),)


def mentions(inst: Instrument, title: str) -> bool:
    """Geht es in der Überschrift um diese Firma und nicht um eine andere, die sie nur streift?"""
    text, names = title.lower(), names_of(inst)
    for other in OTHERS.get(inst.symbol, ()):
        text = text.replace(other, "")
    if inst.symbol in RATERS and classify(title) == "rating" and not text.startswith(names):
        return False
    if (subject := _SUBJECT.search(text)) and not any(subject[1] in n or n.endswith(subject[1]) for n in names):
        return text.find(names[0]) in range(subject.start())
    return any(n in text for n in names) or re.search(rf"\b{re.escape(inst.symbol)}\b", title) is not None


def rate(item: NewsItem, inst: Instrument | None = None) -> NewsItem:
    """Ergänzt Thema, Einordnung und Bedeutung (0–100)."""
    company = inst is None or inst.asset_class is AssetClass.STOCK
    key = item.topic if item.topic in TOPICS else classify(item.title, company)
    topic = TOPICS[key]
    score = topic.weight + (6 if item.official else 0) + 5 * min(item.outlets - 1, 3)
    if not item.official:
        score -= 18 if COMMENTARY.search(item.source) else 0
        score -= 10 if item.title.endswith("?") else 0
        if inst is not None and not mentions(inst, item.title):
            # Der Auftrag oder das Urteil betrifft dann eine andere Firma.
            score, key, topic = score - 25, "context", TOPICS["context"]
    return item.model_copy(
        update={
            "topic": key,
            "topic_label": topic.label,
            "note": item.note or topic.note,
            "importance": max(0, min(100, score)),
        }
    )


def _words(title: str) -> frozenset[str]:
    return frozenset(w for w in _WORD.findall(title.lower()) if w not in _STOP)


def merge(items: list[NewsItem]) -> list[NewsItem]:
    """Gleiche Geschichte aus mehreren Quellen wird eine Meldung; die älteste Fassung ist das Original."""
    kept: list[tuple[NewsItem, frozenset[str], set[str]]] = []
    for item in sorted(items, key=lambda n: (not n.official, n.published_at)):
        words = _words(item.title)
        for i, (other, known, outlets) in enumerate(kept):
            if item.official or abs(other.published_at - item.published_at) > timedelta(hours=48):
                continue
            if item.title == other.title or (words and len(words & known) / len(words | known) >= 0.6):
                outlets.add(item.source)
                symbols = list(dict.fromkeys([*other.symbols, *item.symbols]))
                kept[i] = (other.model_copy(update={"outlets": len(outlets), "symbols": symbols}), known, outlets)
                break
        else:
            kept.append((item, words, {item.source}))
    return [n for n, _, _ in kept]


def freshness(item: NewsItem, now: datetime | None = None) -> float:
    """Rang für die Sortierung: Bedeutung minus Alter. Ein Tag kostet 15 Punkte, eine Woche 45."""
    days = max(0.0, ((now or datetime.now(UTC)) - item.published_at).total_seconds() / 86400)
    return item.importance - 15 * math.log2(1 + days)


def spread(items: list[NewsItem], rank: Callable[[NewsItem], float]) -> list[NewsItem]:
    """Sortiert nach Rang, aber zehn Berichte über dasselbe Ereignis sollen nicht alles andere verdrängen."""
    seen: list[NewsItem] = []
    ranked: list[tuple[float, NewsItem]] = []
    for item in sorted(items, key=rank, reverse=True):
        same = sum(
            n.topic == item.topic
            and n.symbols[:1] == item.symbols[:1]
            and abs(n.published_at - item.published_at) < timedelta(hours=60)
            for n in seen
        )
        seen.append(item)
        ranked.append((rank(item) - (5 if item.topic in ("general", "context") else 15) * same, item))
    return [n for _, n in sorted(ranked, key=lambda r: r[0], reverse=True)]


def arrange(items: list[NewsItem], inst: Instrument | None = None) -> list[NewsItem]:
    now = datetime.now(UTC)
    useful = [
        n for n in items if n.published_at <= now + timedelta(minutes=5) and (n.official or not NOISE.search(n.title))
    ]
    return spread([rate(n, inst) for n in merge(useful)], lambda n: freshness(n, now))
