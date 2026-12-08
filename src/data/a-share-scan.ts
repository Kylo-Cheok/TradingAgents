// SPDX-License-Identifier: Apache-2.0
import { z } from "zod";
import { isCalendarDate } from "../contracts/index.js";
import { badData, chinaDay, decodeAData, EASTMONEY_TOKEN, readAData } from "./a-share-http.js";
import { DataError } from "./errors.js";
import { aShareOf } from "./instrument-key.js";

export const SCAN_SOURCE = "Eastmoney A-share limit pools";
export const MAX_CANDIDATES = 20;
const endpoint = "https://push2ex.eastmoney.com/";
const row = z.object({
  c: z.string().regex(/^\d{6}$/),
  m: z.number().int(),
  n: z.string(),
  lbc: z.number().int().positive(),
  fbt: z.number().int().nonnegative(),
  amount: z.number().nonnegative(),
  hybk: z.string(),
});
const envelope = z.object({
  rc: z.literal(0),
  data: z
    .object({ tc: z.number().int().nonnegative(), qdate: z.coerce.string(), pool: z.array(z.unknown()) })
    .nullable(),
});

export async function scanAShares(
  date: string,
  maxCandidates: number,
  {
    fetch: fetcher = fetch,
    now = new Date(),
    signal,
  }: { fetch?: typeof fetch; now?: Date; signal?: AbortSignal } = {},
) {
  if (!isCalendarDate(date) || date > chinaDay(now))
    throw new DataError("invalid", "A-share scan needs a valid date that is not in the future in Shanghai", {
      source: SCAN_SOURCE,
    });
  if (!Number.isInteger(maxCandidates) || maxCandidates < 1 || maxCandidates > MAX_CANDIDATES)
    throw new DataError("invalid", `max-candidates must be between 1 and ${MAX_CANDIDATES}`, {
      source: SCAN_SOURCE,
    });
  const compact = date.replaceAll("-", "");
  const readPool = async (path: string, sort: string) => {
    const res = await readAData(
      fetcher,
      SCAN_SOURCE,
      endpoint + path,
      { ut: EASTMONEY_TOKEN, dpt: "wz.ztzt", Pageindex: "0", pagesize: "10000", sort, date: compact },
      signal,
    );
    const body = await decodeAData(SCAN_SOURCE, signal, () => res.json());
    const answer = envelope.safeParse(body);
    if (!answer.success) throw badData(SCAN_SOURCE);
    const data = answer.data.data;
    if (!data || data.qdate !== compact)
      throw new DataError(
        "no_data",
        `Eastmoney has no confirmed ${path} data for ${date}; no other session was substituted`,
        { source: SCAN_SOURCE },
      );
    if (data.tc !== data.pool.length) throw badData(SCAN_SOURCE);
    return data.pool;
  };
  const [rawUp, down, broken] = await Promise.all([
    readPool("getTopicZTPool", "fbt:asc"),
    readPool("getTopicDTPool", "fund:asc"),
    readPool("getTopicZBPool", "fbt:asc"),
  ]);
  const parsed = z.array(row).safeParse(rawUp);
  if (!parsed.success) throw badData(SCAN_SOURCE);
  const up = parsed.data;
  const highestBoard = up.reduce((max, stock) => Math.max(max, stock.lbc), 0);
  const attempts = up.length + broken.length;
  const brokenPercent = attempts ? (100 * broken.length) / attempts : null;
  // As in the legacy scan, but an unavailable turnover figure is not scored as zero turnover.
  const score = Math.max(
    0,
    Math.min(
      100,
      50 +
        (up.length > 100 ? 20 : up.length > 60 ? 10 : up.length < 30 ? -20 : up.length < 60 ? -10 : 0) +
        (down.length > 20 ? -30 : down.length > 10 ? -15 : down.length > 5 ? -5 : 0) +
        (highestBoard >= 8 ? 15 : highestBoard >= 5 ? 10 : highestBoard >= 3 ? 5 : -15) +
        (brokenPercent === null
          ? 0
          : brokenPercent < 20
            ? 10
            : brokenPercent < 30
              ? 5
              : brokenPercent > 50
                ? -20
                : brokenPercent > 40
                  ? -10
                  : 0),
    ),
  );
  const status =
    score >= 80 ? "高潮" : score >= 60 ? "较强" : score >= 40 ? "一般" : score >= 20 ? "较弱" : "极弱";
  const canScreen = down.length <= 20 && score >= 20;
  const group = new Map<string, number>();
  for (const { hybk } of up) if (hybk.trim()) group.set(hybk.trim(), (group.get(hybk.trim()) ?? 0) + 1);
  const themes = [...group]
    .sort((a, b) => b[1] - a[1])
    .slice(0, 3)
    .map(([industry, limitUp]) => ({ industry, limit_up: limitUp }));
  const active = new Set(themes.map((theme) => theme.industry));
  const found = new Map<
    string,
    { symbol: string; name: string; industry: string; boards: number; score: number }
  >();
  if (canScreen) {
    for (const stock of up) {
      const key = aShareOf(stock.c);
      if (!key || stock.m !== (key.venue === "XSHG" ? 1 : 0)) continue;
      const industry = stock.hybk.trim();
      const inTheme = active.has(industry);
      if (!inTheme && stock.lbc < 2) continue;
      const points = inTheme
        ? stock.lbc * 20 +
          (stock.fbt >= 90000 && stock.fbt < 100000 ? 15 : 0) +
          (stock.amount > 500_000_000 ? 10 : 0)
        : stock.lbc * 15;
      if (points < 30 || (found.get(key.key)?.score ?? 0) >= points) continue;
      found.set(key.key, { symbol: key.key, name: stock.n, industry, boards: stock.lbc, score: points });
    }
  }
  return {
    date,
    limit_up: up.length,
    limit_down: down.length,
    broken: broken.length,
    highest_board: highestBoard,
    broken_percent: brokenPercent,
    score,
    status,
    can_screen: canScreen,
    themes,
    candidates: [...found.values()]
      .sort((a, b) => b.score - a.score || a.symbol.localeCompare(b.symbol))
      .slice(0, maxCandidates),
  };
}

export type AShareScan = Awaited<ReturnType<typeof scanAShares>>;
