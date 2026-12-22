"use client";

import { createContext, useContext } from "react";
import { money } from "./format";

/** Währung des Depots, dessen Beträge gerade angezeigt werden. */
export const DepotCurrency = createContext("EUR");
export const useCurrency = () => useContext(DepotCurrency);
export function useMoney() {
  const currency = useCurrency();
  return (value: number | null | undefined, options?: { signed?: boolean; digits?: number }) => money(value, currency, options);
}
export const CURRENCIES = [["EUR", "Euro"], ["CHF", "Franken"], ["USD", "US-Dollar"]] as const;
export type Currency = (typeof CURRENCIES)[number][0];
