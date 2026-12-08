// SPDX-License-Identifier: Apache-2.0
import { z } from "zod";
import type { Clock } from "../contracts/index.js";
import { chinaDay } from "../data/a-share-http.js";
import { type AShareScan, MAX_CANDIDATES } from "../data/a-share-scan.js";
import type { AShareSentiment } from "../data/a-share-sentiment.js";
import type { AShares } from "../data/capabilities.js";
import { defineTool } from "./tool.js";
import { instrument, isoDate, oneLine, provenanceOf, roomIn, shownOf } from "./tool-text.js";

export function aShareScanTool(data: AShares, clock: Clock) {
  return defineTool({
    name: "a_share_scan",
    description:
      "Scan mainland China's A-share limit pools by Shanghai session date. Returns limit-up, limit-down, broken-limit breadth, industries and ranked screening candidates. These are research candidates, not trade instructions.",
    kind: "data",
    parallelSafe: true,
    input: z.object({
      date: isoDate.optional(),
      max_candidates: z.number().int().min(1).max(MAX_CANDIDATES).default(5),
    }),
    output: z.custom<AShareScan>(),
    async run({ date, max_candidates }, { signal }) {
      const result = await data.scan(date ?? chinaDay(clock()), max_candidates, { signal });
      return {
        payload: result.data,
        provenance: provenanceOf(result, { subject: "Mainland A-shares", as_of: result.data.date }),
        summary: `${result.data.candidates.length} A-share candidates`,
      };
    },
    render(scan, { room }) {
      const head = [
        `${scan.date}, limit up ${scan.limit_up}, limit down ${scan.limit_down}, broken ${scan.broken}, highest streak ${scan.highest_board}, breadth score ${scan.score}/100 (${scan.status})`,
        `Screening gate: ${scan.can_screen ? "open" : "closed"}. Industry leaders by limit-up count: ${scan.themes.map((t) => `${oneLine(t.industry)} ${t.limit_up}`).join(", ") || "none"}.`,
      ];
      return [
        ...head,
        ...shownOf(
          scan.candidates.map((stock) =>
            oneLine(
              `${stock.symbol} ${stock.name}, ${stock.industry}, ${stock.boards} consecutive limits, screen score ${stock.score}`,
            ),
          ),
          roomIn(room, head),
        ),
      ];
    },
  });
}

export function aShareSentimentTool(data: AShares, clock: Clock) {
  return defineTool({
    name: "a_share_sentiment",
    description:
      "Mainland A-share retail attention from Eastmoney, Xueqiu, Baidu and market breadth. Attention is not explicit bullish/bearish sentiment; live rankings are not included for historical dates.",
    kind: "data",
    parallelSafe: true,
    input: z.object({ symbol: instrument, date: isoDate.optional() }),
    output: z.custom<AShareSentiment>(),
    async run({ symbol, date }, { signal }) {
      const result = await data.sentiment(symbol, date ?? chinaDay(clock()), { signal });
      return {
        payload: result.data,
        provenance: provenanceOf(result, { subject: result.data.symbol, as_of: result.data.date }),
      };
    },
    render(result, { room }) {
      const head = [
        `${result.symbol} through ${result.date} (Shanghai); attention, not sentiment labels`,
        ...(result.live_rankings_included ? [] : ["Live rankings omitted for this historical date."]),
        `Market breadth: ${oneLine(JSON.stringify(result.breadth))}`,
      ];
      const rows = result.attention.map(({ source, error, rows }) =>
        oneLine(
          `${source}: ${error ? `unavailable (${error})` : rows.length ? JSON.stringify(rows) : "no matching entry in the available rows"}`,
        ),
      );
      return [...head, ...shownOf(rows, roomIn(room, head))];
    },
  });
}
