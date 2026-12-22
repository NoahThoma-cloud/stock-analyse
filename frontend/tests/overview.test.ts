import { describe, expect, it } from "vitest";
import type { PortfolioView, PositionView, RiskSettingsBody, SignalOut } from "@/lib/api-types";
import { fillMask, heroLayout, labelTop, priceTrail, random, trailDots } from "@/lib/dots";
import { dotName, dotValue, floorTo, headline, heroDots, level, limitHeadline, limitsInMoney, riskAt, signalPhrase, stopOptions, topSignals } from "@/lib/story";

const plain = (s: string) => s.replace(/[\u00a0\u202f]/g, " ");
const position = (over: Partial<PositionView> = {}): PositionView => ({
  id: "1", symbol: "BTC-EUR", name: "Bitcoin", asset_class: "crypto", sector: null, currency: "EUR", quantity: 0.018, avg_price: 42533.51, price: 42451.1, fx: 1,
  cost: 765.6, value: 764.12, priced: true, pnl: -1.48, pnl_pct: -0.19, day_change: 4.75, day_change_pct: 0.63, weight_pct: 15.3, stop_loss: 40811.76, take_profit: null,
  open_risk: 29.51, opened_at: "2026-12-22T10:36:00Z", note: null, quote: null, error: null, ...over,
});
const portfolio = (over: Partial<PortfolioView> = {}): PortfolioView => ({
  id: "p", name: "Paper-Konto", kind: "paper", base_currency: "EUR", cash: 4233.63, deposited: 5000, flows: 5000, realized_pnl: 0, unrealized_pnl: 0, positions_value: 764.12, equity: 4997.75,
  total_pnl: -2.25, total_return_pct: -0.04, day_pnl: -2.25, day_pnl_pct: -0.045, day_basis: "created", open_risk: 29.51, open_risk_pct: 0.59, exposure_pct: 15.3, positions: [position()],
  is_demo: false, has_stale: false, unpriced: [], as_of: "2026-12-22T15:12:50Z", ...over,
});
const settings: RiskSettingsBody = { risk_per_trade_pct: 0.75, max_risk_per_trade_pct: 1, max_open_risk_pct: 5, max_position_pct: 20, max_crypto_pct: 20, daily_loss_limit_pct: 3, min_risk_reward: 1.5, target_allocation: {} };

describe("Punktbild", () => {
  const disc = { width: 300, height: 300, ink: (x: number, y: number) => (x - 150) ** 2 + (y - 150) ** 2 < 140 ** 2 };
  it.each([1, 57, 761, 4995])("setzt genau %i Punkte", (n) => expect(fillMask(disc, n, random(1)).points).toHaveLength(n));
  it("kommt ohne Punkte aus und bleibt bei gleichem Startwert gleich", () => {
    expect(fillMask(disc, 0, random(1)).points).toEqual([]);
    expect(fillMask(disc, 90, random(5))).toEqual(fillMask(disc, 90, random(5)));
    expect(trailDots(40, random(5))).toEqual(trailDots(40, random(5)));
  });
  it("zeichnet die Spur linear zum Kurs und innerhalb des Rahmens", () => {
    const box = { x0: 100, x1: 900, top: 50, bottom: 450, start: [230, 420] as [number, number] };
    const rising = priceTrail(Array.from({ length: 40 }, (_, i) => 100 + i), 139, box);
    expect(rising.ys[0]!).toBeGreaterThanOrEqual(230);
    expect(rising.end[0]).toBe(900);
    // Gleichmäßiger Anstieg heißt gerade Linie.
    expect(rising.ys[200]!).toBeCloseTo((rising.ys[40]! + rising.ys[360]!) / 2, 0);
    for (const closes of [[100, 80, 130, 60, 140, 90, 100], [100, 90, 80, 70, 60, 50, 40], [100, 100, 100, 100, 100, 100, 100]]) {
      const t = priceTrail(closes, closes.at(-1)!, box);
      expect(Math.min(...t.ys)).toBeGreaterThanOrEqual(box.top - 1);
      expect(Math.max(...t.ys)).toBeLessThanOrEqual(box.bottom + 1);
      expect(t.ys.every(Number.isFinite)).toBe(true);
    }
  });
  it("setzt die Beschriftung neben die Spur, nie darauf", () => {
    const box = { x0: 100, x1: 900, top: 50, bottom: 450 };
    const space = { from: 830, to: 970, height: 26, gap: 17, bottom: 500 };
    for (const end of [[60, 80, 120, 100, 70, 72], [60, 40, 20, 50, 90, 92], [50, 52, 51, 50, 52, 51], [90, 80, 70, 60, 50, 40], [40, 50, 60, 70, 80, 90]]) {
      const t = priceTrail(end, end.at(-1)!, box);
      const top = labelTop(t, space);
      expect(top).toBeGreaterThanOrEqual(0);
      expect(top + 26).toBeLessThanOrEqual(500);
      const near = t.ys.filter((_, i) => t.xs[i]! >= 830);
      expect(near.every((y) => y < top - 10 || y > top + 36)).toBe(true);
    }
  });
  it.each([320, 390, 768, 1024, 1440])("passt bei %i Pixeln Breite, auch mit langen Zahlen", (width) => {
    for (const ratio of [1.2, 2.6, 5.2]) {
      const l = heroLayout(width, ratio, true);
      expect(l.x + ratio * l.fontSize).toBeLessThanOrEqual(width);
      expect(l.trail!.x1).toBeGreaterThan(l.trail!.x0);
    }
  });
});

describe("Punktwert", () => {
  it.each([[4997, 1], [6250, 1], [6251, 2], [12500, 2], [25000, 5], [40000, 10], [1_000_000, 200], [100, 0.02], [0, 1]])("%i € ergibt %f € je Punkt", (amount, value) => expect(dotValue(amount)).toBe(value));
  it("benennt ihn", () => {
    expect(dotName(1)).toBe("ein Euro");
    expect(plain(dotName(5))).toBe("5 €");
    expect(dotName(0.02)).toBe("2 Cent");
  });
  it("teilt das Depot vollständig auf", () => {
    expect(heroDots(portfolio())).toEqual({ text: "4.998", value: 1, cash: 4234, others: 0, kept: 0, trail: 764 });
    const full = heroDots(portfolio({ equity: 5000, cash: 0, positions: [position({ value: 4000 }), position({ id: "2", value: 1000 })] }));
    expect(full).toMatchObject({ cash: 0, others: 1000, kept: 1750, trail: 2250 });
    expect(heroDots(portfolio({ equity: 0, cash: 0, positions: [] }))).toMatchObject({ cash: 0, trail: 0 });
  });
});

describe("Aussagen", () => {
  it("formuliert die Überschrift aus den Zahlen", () => {
    expect(plain(headline(portfolio()))).toBe("Bitcoin hält sich über 42.000 €. Dein Depot gibt leicht nach.");
    expect(plain(headline(portfolio({ day_pnl_pct: 1.4, positions: [position({ day_change_pct: 3 })] })))).toBe("Bitcoin steigt auf 42.451 €. Dein Depot legt deutlich zu.");
    expect(headline(portfolio({ positions: [] }))).toContain("Kapital liegt bereit");
    expect(headline(portfolio({ equity: 0, positions: [] }))).toContain("leer");
    expect(headline(portfolio({ day_pnl_pct: null, positions: [position({ price: null, day_change_pct: null })] }))).toContain("fehlen");
  });
  it("rundet nach unten und lässt Nullen weg", () => {
    expect(floorTo(42451, 2)).toBe(42000);
    expect(floorTo(0.6927, 2)).toBe(0.69);
    expect(plain(level(41450, "EUR", "crypto"))).toBe("41.450 €");
    expect(plain(level(40811.76, "EUR", "crypto"))).toBe("40.811,76 €");
  });
  it("nennt die engste Grenze", () => {
    expect(plain(limitHeadline(limitsInMoney(portfolio(), settings)))).toBe("Bei Krypto ist noch Platz für 235 €");
    expect(plain(limitHeadline(limitsInMoney(portfolio(), { ...settings, max_crypto_pct: 10 })))).toBe("Dein Krypto-Anteil liegt 264 € über der Grenze");
    expect(plain(limitHeadline(limitsInMoney(portfolio(), settings), "CHF"))).toBe("Bei Krypto ist noch Platz für 235 CHF");
    expect(limitHeadline(limitsInMoney(portfolio({ positions: [], open_risk: 0, day_pnl: 3 }), settings))).toContain("frei");
  });
  it("beschreibt Signale und zeigt je Wert nur eines, echte Daten zuerst", () => {
    const s = (symbol: string, quality: number, is_demo = false) => ({ symbol, name: symbol, kind: "breakout", label: "Ausbruch", direction: "short", quality, is_demo, bar_time: 1 }) as SignalOut;
    expect(signalPhrase(s("XRP", 1))).toBe("XRP bricht nach unten aus");
    expect(signalPhrase({ ...s("XRP", 1), kind: "neu" })).toBe("XRP: Ausbruch");
    expect(topSignals([s("A", 60), s("A", 80), s("D", 99, true), s("B", 70), s("X", 90)], "X").map((x) => `${x.symbol}${x.quality}`)).toEqual(["A80", "B70", "D99"]);
  });
});

describe("Stop-Vorschläge", () => {
  const now = Date.parse("2026-12-22T15:00:00Z") / 1000;
  const bar = (date: string, low: number) => ({ time: Date.parse(`${date}T00:00:00Z`) / 1000, low });
  it("schlägt das Tief von gestern vor, nicht das von heute", () => {
    expect(stopOptions(position(), [bar("2026-12-21", 41516.06), bar("2026-12-22", 42000)], now)).toEqual([{ key: "low", name: "Nachziehen", hint: "Unter dem Tief von gestern", stop: 41450 }]);
  });
  it("lockert nie, bleibt unter dem Kurs und nennt ältere Tage mit Datum", () => {
    expect(stopOptions(position({ stop_loss: 41500 }), [bar("2026-12-21", 41516)], now)).toEqual([]);
    expect(stopOptions(position(), [bar("2026-12-21", 42600)], now)).toEqual([]);
    expect(stopOptions(position(), [bar("2026-12-18", 41516)], now)[0]!.hint).toBe("Unter dem Tief vom 18. Dezember");
    expect(stopOptions(position({ price: null }), [bar("2026-12-21", 41516)], now)).toEqual([]);
  });
  it("bietet im Gewinn den Einstand an", () => expect(stopOptions(position({ avg_price: 41000 }), [], now)).toEqual([{ key: "cost", name: "Auf den Einstand", hint: "Nahe an deinem Kaufkurs", stop: 41000 }]));
  it("rechnet das Restrisiko", () => {
    expect(riskAt(position(), 41450)).toBeCloseTo(18.02, 2);
    expect(riskAt(position(), null)).toBe(764.12);
    expect(riskAt(position(), 50000)).toBe(0);
  });
});
