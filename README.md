# Atlas AI

Persönliches Investment-Dashboard für Aktien, ETFs, Krypto und Devisen. Atlas beobachtet Märkte, berechnet Indikatoren, sucht nach Handelssignalen, überwacht dein Portfolio und erstellt mit Claude strukturierte Analysen.

Gehandelt wird ausschließlich simuliert (Paper-Trading). Ein Broker ist nicht angebunden, Atlas kann kein echtes Geld bewegen.

> Atlas ist ein Werkzeug für deine eigene Recherche und keine Anlageberatung. Signale und Szenarien sind keine sicheren Prognosen. Du kannst dein eingesetztes Kapital verlieren.

## Starten

Du brauchst [Docker](https://docs.docker.com/get-docker/) mit Compose.

```bash
./scripts/setup.sh              # legt .env mit zufälligen Geheimnissen an
docker compose up -d --build
```

Öffne <http://localhost:3000> und lege dein Konto an. Danach ist die Registrierung geschlossen.

Unter Windows führst du das Skript in Git Bash oder WSL aus. Alternativ kopierst du `.env.example` nach `.env` und füllst `SECRET_KEY` und `POSTGRES_PASSWORD` selbst aus.

Aktualisieren: `git pull && docker compose up -d --build`. Datenbank-Migrationen laufen dabei automatisch.

## Datenquellen

Ohne Schlüssel liefert Atlas reale Kryptokurse, die täglichen Referenzkurse der EZB, Nachrichten zu deinen Aktien und die Pflichtmeldungen und Bilanzzahlen der US-Börsenaufsicht. Echte Aktienkurse brauchen einen Schlüssel, für US-Aktien reicht ein kostenloser.

### Aktienkurse ohne Kosten

1. Lege auf <https://twelvedata.com> ein kostenloses Konto an und trage den Schlüssel als `TWELVEDATA_API_KEY` in `.env` ein. Damit bekommst du Kurse und Kerzen für US-Aktien, US-ETFs und Devisen.
2. Optional: Hol dir auf <https://www.alphavantage.co/support/#api-key> einen kostenlosen Schlüssel für `ALPHAVANTAGE_API_KEY`. Er ergänzt Schlusskurse für Xetra-Werte und bestätigte Termine für Quartalszahlen.
3. Starte neu mit `docker compose up -d`.

| Kostenlos | Nur mit bezahltem Tarif |
|---|---|
| US-Aktien und US-ETFs, auch im Tagesverlauf | Kurse im Tagesverlauf von Xetra, London und der Schweizer Börse |
| Schlusskurse vieler Xetra-Werte (25 Abrufe pro Tag) | KI-Analyst mit Claude |
| Nachrichten, Pflichtmeldungen, Berichtstermine, Bilanzzahlen von US-Firmen | Kalender für kommende Dividenden |

### Alle Quellen

| Quelle | Variable | Liefert | Qualität |
|---|---|---|---|
| Binance | ohne Schlüssel | Krypto: Kurse, Kerzen, WebSocket-Stream | Echtzeit |
| CoinGecko | `COINGECKO_API_KEY` (optional) | Krypto, falls Binance ausfällt | verzögert |
| Frankfurter (EZB) | ohne Schlüssel | Devisen: ein Referenzkurs pro Arbeitstag | Tagesschluss |
| US-Börsenaufsicht SEC | ohne Schlüssel | Pflichtmeldungen, Berichtstermine, Bilanzzahlen | amtlich, Bilanzzahlen je Quartal |
| Google News | ohne Schlüssel | Meldungen je Aktie auf Deutsch | laufend |
| Twelve Data | `TWELVEDATA_API_KEY` | Aktien, ETFs, Devisen, auch intraday | je nach Tarif |
| Financial Modeling Prep | `FMP_API_KEY` | weitere Kennzahlen, nicht nötig | Tagesdaten |
| Alpha Vantage | `ALPHAVANTAGE_API_KEY` | Schlusskurse, bestätigte Berichtstermine, Ersatz für Nachrichten | Tagesschluss |
| EZB, Fed, CoinDesk | ohne Schlüssel | Meldungen zum Gesamtmarkt per RSS | laufend |
| Anthropic | `ANTHROPIC_API_KEY` | KI-Analyst | kostet pro Bericht |

Der Feed von Google News ist laut Google nur für den privaten, nicht kommerziellen Gebrauch erlaubt. Betreibst du Atlas anders, entferne ihn über `NEWS_RSS_FEEDS`.

Welche Börsenplätze du abrufen darfst, hängt vom Tarif des Anbieters ab. Atlas hält die eingestellten Grenzen ein und zeigt sonst den letzten bekannten Kurs als veraltet an.

### Kennzeichnung

Jeder Kurs trägt Quelle, Zeitpunkt und eine Kennzeichnung: **Echtzeit**, **Verzögert**, **Tagesschluss** oder **Demo**. Fehlende Werte erscheinen als Strich, nie als erfundene Zahl.

`DATA_MODE` legt fest, wann Demo-Daten erscheinen:

- `auto` (Standard): reale Quellen. Demo-Daten nur für Anlageklassen, für die kein Anbieter eingerichtet ist.
- `live`: niemals Demo-Daten.
- `demo`: ausschließlich künstliche Kurse, zum Ausprobieren ohne Internet.

### So sortiert Atlas Nachrichten

Jede Meldung bekommt nach festen Regeln ein Thema (etwa Quartalszahlen, Prognose, Übernahme, Rückruf) und eine Bedeutung von 0 bis 100. Pflichtmeldungen und Themen, die Kurse oft bewegen, stehen oben. Kommentare, Analystenmeinungen und Berichte, die eine Firma nur streifen, rutschen nach unten. Berichte über dasselbe Ereignis werden zusammengefasst. Die Regeln stehen in `backend/app/marketdata/newsdesk.py`. Sie können eine Überschrift falsch einordnen und sagen nichts darüber, ob ein Kurs steigt oder fällt.

Berichtstermine ohne Alpha-Vantage-Schlüssel sind geschätzt: Termin des Vorjahres plus 52 Wochen.

Fällt ein Anbieter aus, springt Atlas nicht auf Demo-Daten um, sondern meldet den Ausfall.

## Funktionen

- **Dashboard:** Depotwert, Tagesergebnis, Risiko, Watchlist, Signale, Marktstimmung, Marktüberblick
- **Nachrichten:** wichtige Meldungen zu Depot und Watchlist, Kalender der Quartalszahlen, Notenbanken
- **Chart:** Kerzen von 1 Minute bis 1 Woche, EMA 9/20/50/200, RSI, MACD, Bollinger, VWAP, ATR, Unterstützung und Widerstand, Trendlinien, Fibonacci, eigene Zeichnungen
- **Scanner:** zehn Signalarten auf abgeschlossenen Kerzen, jeweils mit Begründung, Einstieg, Stop, Ziel und bisheriger Trefferquote dieser Regel
- **KI-Analyst:** Einzelanalyse, Vergleich, Portfolio, Makro und Marktüberblick mit Szenarien, Quellen und fehlenden Daten. Ohne Schlüssel entstehen Einzelanalyse und Marktüberblick nach festen Regeln.
- **Portfolio:** mehrere Depots in Euro, Franken oder Dollar, Gewinn und Verlust, Sektoren, Währungen, Drawdown, Korrelation, Value at Risk, Expected Shortfall, Rebalancing. Aktiensplits werden verbucht, Dividenden nicht.
- **Risiko:** Positionsgrößen-Rechner und Limits
- **Paper-Trading:** Market-, Limit- und Stop-Orders mit angenommener Gebühr und Kursabweichung
- **Alarme:** Kursmarken, Tagesbewegung, Signale, Stop-Loss in eigenen Depots, wichtige Meldungen und Quartalszahlen gehaltener Aktien

### Schutz vor Überrisiko

Jede Paper-Order durchläuft zwei Schritte: prüfen, dann innerhalb von zwei Minuten bestätigen. Beim Bestätigen rechnet der Server mit dem dann aktuellen Kurs neu. Er lehnt ab, wenn

- kein Stop-Loss gesetzt ist,
- das Risiko pro Trade über deinem Limit liegt (Standard 1 %, Obergrenze 2 %),
- offenes Gesamtrisiko, Positionsgröße oder Krypto-Anteil ein Limit überschreiten,
- dein Tagesverlust-Limit erreicht ist.

Ein gesetzter Stop lässt sich nachziehen, aber nicht entfernen. Kurslücken können trotzdem größere Verluste verursachen als berechnet.

## Aufbau

```
Browser ── Next.js (web) ── FastAPI (api) ── PostgreSQL
                                │
                                └── Redis ── Worker: Kurse, Scanner, Alarme, Paper-Orders
```

| Ordner | Inhalt |
|---|---|
| `backend/app/marketdata` | Anbieter mit gemeinsamer Schnittstelle, Auswahl, Zwischenspeicher, Abfragegrenzen |
| `backend/app/quant` | Indikatoren, Kursmarken, Signale, Risikokennzahlen |
| `backend/app/ai` | Claude-Anbindung, Werkzeuge, Berichtsformat |
| `backend/app/services` | Portfolio, Orders, Alarme, Scanner, Nachrichten, Splits |
| `backend/app/api` | REST und WebSocket, Dokumentation unter `/api/docs` im Entwicklungsmodus |
| `frontend/app`, `frontend/components` | Oberfläche |

Einen neuen Datenanbieter ergänzt du als Klasse in `backend/app/marketdata/providers` und trägst ihn in `backend/app/marketdata/service.py` ein.

## Entwickeln

Voraussetzungen: Python 3.12 oder neuer mit [uv](https://docs.astral.sh/uv/), Node 22 oder neuer, PostgreSQL und Redis auf den Standardports.

```bash
# Backend mit eingebautem Worker
cd backend
uv sync
uv run alembic upgrade head
RUN_WORKER_IN_API=true uv run uvicorn app.main:app --reload

# Frontend
cd frontend
npm install
npm run dev
```

Prüfen:

```bash
cd backend  && uv run ruff check . && uv run mypy app && uv run pytest   # nutzt die Datenbank atlas_test
cd frontend && npm run typecheck && npm test && npm run build
```

Nach Änderungen an der API erzeugt `npm run types` die TypeScript-Typen neu.

## Betrieb

- **Zugriff von außen:** Atlas lauscht nur auf `127.0.0.1`. Für andere Geräte setzt du einen HTTPS-Proxy davor und passt `ALLOWED_ORIGINS` und `COOKIE_SECURE=true` an.
- **Sicherung:** `docker compose exec db pg_dump -U atlas atlas > atlas.sql`
- **Protokolle:** `docker compose logs -f api worker`
- **KI-Kosten:** Jede Analyse kostet Tokens deines Anthropic-Kontos. `AI_DAILY_LIMIT` begrenzt die Anzahl pro Tag. Portfolio-Analysen übermitteln Depotname, Positionen und Beträge an Anthropic, nicht aber deine E-Mail-Adresse.
