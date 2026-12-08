// SPDX-License-Identifier: Apache-2.0
import { chinaDay } from "../data/a-share-http.js";
import { type AShareScan, MAX_CANDIDATES, SCAN_SOURCE, scanAShares } from "../data/a-share-scan.js";
import type { Args } from "./args.js";

export function scanOptions(flags: Args["values"], now = new Date()) {
  return {
    date: flags.date ?? chinaDay(now),
    max: flags["max-candidates"] === undefined ? 5 : Number(flags["max-candidates"]),
    method: flags["scan-method"] === "engineered" ? "engineered" : "agent",
  } as const;
}

export async function scanForCli(flags: Args["values"], signal: AbortSignal) {
  const now = new Date();
  const { date, max, method } = scanOptions(flags, now);
  // Give the agent a larger, bounded pool to choose from; the requested research count stays fixed.
  const scan = await scanAShares(date, method === "agent" && !flags["scan-only"] ? MAX_CANDIDATES : max, {
    now,
    signal,
  });
  return { scan, max, method, historical: date < chinaDay(now) };
}

export function researchQuestion(scan: AShareScan, max: number, method: "agent" | "engineered"): string {
  const table = scan.candidates.map(({ symbol, score, boards }) => ({ symbol, score, boards }));
  const pick =
    method === "agent"
      ? `Compare only the listed candidates, using a_share_scan if you need industry concentrations. Pick at most ${max} for deeper research, explaining why. Do not add symbols outside the list.`
      : `Research these ${table.length} rule-ranked candidates. Do not add or substitute other symbols.`;
  return `请用中文撰写 A 股扫描研究报告（上海交易日 ${scan.date}）。 ${pick}
Verified ${SCAN_SOURCE} snapshot: ${JSON.stringify({ date: scan.date, limit_up: scan.limit_up, limit_down: scan.limit_down, broken: scan.broken, highest_board: scan.highest_board, score: scan.score, candidates: table })}.
Ask the a-share research agent to cross-check each chosen stock's price action, industry, news, fundamentals and material risks. Use a_share_sentiment for retail attention, and explain missing data. Market evidence must not be later than ${scan.date}; do not use live-only services for an earlier session or claim that forward-adjusted history is point-in-time. Distinguish screening scores from investment conclusions, and cite tool evidence. Do not place orders or record a simulated position.`;
}
