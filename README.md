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

Ohne Schlüssel liefert Atlas reale Kryptokurse und die täglichen Referenzkurse der EZB. Für alles Weitere trägst du Schlüssel in `.env` ein und startest neu (`docker compose up -d`).

| Quelle | Variable | Liefert | Qualität |
|---|---|---|---|
| Binance | ohne Schlüssel | Krypto: Kurse, Kerzen, WebSocket-Stream | Echtzeit |
| CoinGecko | `COINGECKO_API_KEY` (optional) | Krypto, falls Binance ausfällt | verzögert |
| Frankfurter (EZB) | ohne Schlüssel | Devisen: ein Referenzkurs pro Arbeitstag | Tagesschluss |
| Twelve Data | `TWELVEDATA_API_KEY` | Aktien, ETFs, Devisen, auch intraday | je nach Tarif |
| Financial Modeling Prep | `FMP_API_KEY` | Fundamentaldaten, Unternehmensnachrichten | Tagesdaten |
| Alpha Vantage | `ALPHAVANTAGE_API_KEY` | Ersatz für Kurse, Fundamentaldaten, Nachrichten | Tagesschluss |
| EZB, Fed, CoinDesk | ohne Schlüssel | Nachrichten per RSS | laufend |
| Anthropic | `ANTHROPIC_API_KEY` | KI-Analyst | |

Welche Börsenplätze du abrufen darfst, hängt vom Tarif des Anbieters ab. Kostenlose Tarife decken oft nur US-Werte ab und haben enge Abfragegrenzen. Atlas hält die eingestellten Grenzen ein und zeigt sonst den letzten bekannten Kurs als veraltet an.

### Kennzeichnung

Jeder Kurs trägt Quelle, Zeitpunkt und eine Kennzeichnung: **Echtzeit**, **Verzögert**, **Tagesschluss** oder **Demo**. Fehlende Werte erscheinen als Strich, nie als erfundene Zahl.

`DATA_MODE` legt fest, wann Demo-Daten erscheinen:

- `auto` (Standard): reale Quellen. Demo-Daten nur für Anlageklassen, für die kein Anbieter eingerichtet ist.
- `live`: niemals Demo-Daten.
- `demo`: ausschließlich künstliche Kurse, zum Ausprobieren ohne Internet.

Fällt ein Anbieter aus, springt Atlas nicht auf Demo-Daten um, sondern meldet den Ausfall.

## Funktionen

- **Dashboard:** Depotwert, Tagesergebnis, Risiko, Watchlist, Signale, Marktstimmung, Nachrichten, Marktüberblick
- **Chart:** Kerzen von 1 Minute bis 1 Woche, EMA 9/20/50/200, RSI, MACD, Bollinger, VWAP, ATR, Unterstützung und Widerstand, Trendlinien, Fibonacci, eigene Zeichnungen
- **Scanner:** zehn Signalarten auf abgeschlossenen Kerzen, jeweils mit Begründung, Einstieg, Stop, Ziel und bisheriger Trefferquote dieser Regel
- **KI-Analyst:** Einzelanalyse, Vergleich, Portfolio, Makro und Marktüberblick mit Szenarien, Quellen und fehlenden Daten. Ohne Schlüssel entstehen Einzelanalyse und Marktüberblick nach festen Regeln.
- **Portfolio:** mehrere Depots, Gewinn und Verlust, Sektoren, Währungen, Drawdown, Korrelation, Value at Risk, Expected Shortfall, Rebalancing
- **Risiko:** Positionsgrößen-Rechner und Limits
- **Paper-Trading:** Market-, Limit- und Stop-Orders mit angenommener Gebühr und Kursabweichung
- **Alarme:** Kursmarken, Tagesbewegung, Signale, Stop-Loss in eigenen Depots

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
| `backend/app/services` | Portfolio, Orders, Alarme, Scanner |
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
