import { describe, expect, it } from "vitest";
import { barIndex } from "@/lib/chart-lines";
import { ago, money, parseNumber, percent, price, quantity, toInput } from "@/lib/format";

const plain = (s: string) => s.replace(/[\u00a0\u202f]/g, " ");

describe("parseNumber", () => {
  it.each([
    ["1.234,56", 1234.56], ["1,234.56", 1234.56], ["0,75", 0.75], ["0.75", 0.75], ["1 000", 1000], ["1'000,5", 1000.5],
    ["1.234.567", 1234567], ["1,234,567", 1234567], ["-12,5", -12.5], ["5000", 5000], [",5", 0.5],
  ])("liest %s", (input, expected) => expect(parseNumber(input).value).toBe(expected));
  it.each(["", "abc", "1,2,", "1.2,5", "12.34.56", "12 EUR", "--5", ".", "1e5"])("weist %j zurück", (input) => expect(parseNumber(input).value).toBeNull());
  it("duldet ein Trennzeichen während der Eingabe", () => expect(parseNumber("12,").value).toBe(12));
  it("meldet Eingaben, die auch Tausender sein könnten", () => {
    expect(parseNumber("1.234")).toEqual({ value: 1.234, ambiguous: true });
    expect(parseNumber("1,234")).toEqual({ value: 1.234, ambiguous: true });
    expect(parseNumber("0.123").ambiguous).toBe(false);
    expect(parseNumber("12.34").ambiguous).toBe(false);
  });
  it("liest eigene Ausgaben wieder ein", () => {
    for (const v of [0.000123, 1.0845, 63250.5, 1234567]) expect(parseNumber(toInput(v)).value).toBe(v);
  });
});

describe("Formatierung", () => {
  it("wählt Nachkommastellen nach Größenordnung", () => {
    expect(price(1.08456, "USD", "forex")).toBe("1,0846");
    expect(plain(price(0.1234, "EUR", "crypto"))).toBe("0,1234 €");
    expect(plain(price(182.5, "USD", "stock"))).toBe("182,50 $");
  });
  it("zeigt fehlende Werte als Strich, nie als 0", () => {
    expect(price(null)).toBe("–");
    expect(money(undefined)).toBe("–");
    expect(percent(Number.NaN)).toBe("–");
  });
  it("setzt Vorzeichen und rundet Stückzahlen nie auf", () => {
    expect(plain(money(12, "EUR", { signed: true }))).toBe("+12,00 €");
    expect(percent(-1.234, { signed: true })).toBe("-1,23 %");
    expect(quantity(0.12345678)).toBe("0,123456");
    expect(quantity(2.9999999)).toBe("2,999999");
  });
  it("nennt das Alter", () => {
    const now = Date.parse("2026-01-02T12:00:00Z");
    expect(ago("2026-01-02T11:58:00Z", now)).toBe("vor 2 Min.");
    expect(ago("2026-01-01T11:00:00Z", now)).toBe("vor 1 Tag");
  });
});

describe("barIndex", () => {
  const times = [100, 200, 300, 600];
  it("findet Kerzen, interpoliert Lücken und verlängert über die Ränder", () => {
    expect(barIndex(times, 200)).toBe(1);
    expect(barIndex(times, 450)).toBe(2.5);
    expect(barIndex(times, 900)).toBe(4);
    expect(barIndex(times, 0)).toBe(-1);
  });
});
