// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/**
 * Which providers serve each capability, in order. Mainland equity requests try the local market source
 * first, other securities use Tauric then Yahoo where available. Prediction-market odds come from Polymarket.
 * A provider that is not configured, or does not implement the method asked, is skipped.
 */
import type { Capability } from "./capabilities.js";

export type ProviderName = "aShare" | "tauric" | "yahoo" | "polymarket";

export const ROUTES: { readonly [Name in Capability]: readonly ProviderName[] } = {
  aShares: ["aShare"],
  quotes: ["aShare", "tauric", "yahoo"],
  priceHistory: ["aShare", "tauric", "yahoo"],
  statements: ["aShare", "tauric"],
  filings: ["tauric"],
  news: ["aShare", "tauric"],
  profiles: ["aShare", "tauric"],
  ownership: ["tauric"],
  corporateActions: ["tauric"],
  technicals: ["tauric"],
  macroSeries: ["tauric"],
  instruments: ["tauric"],
  syntheses: ["tauric"],
  crossSections: ["tauric"],
  markets: ["tauric"],
  predictionMarkets: ["polymarket"],
};
