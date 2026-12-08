// SPDX-License-Identifier: Apache-2.0
import { z } from "zod";
import { addDays, errorText, isCalendarDate } from "../contracts/index.js";
import { badData, chinaDay, chinaTime, decodeAData, numberOf, readAData, textOf } from "./a-share-http.js";
import { scanAShares } from "./a-share-scan.js";
import { DataError } from "./errors.js";
import { aShareOf } from "./instrument-key.js";

const records = z.array(z.record(z.string(), z.unknown()));
type Row = Record<string, unknown>;

export async function aShareSentiment(
  symbol: string,
  date: string,
  {
    fetch: fetcher = fetch,
    now = new Date(),
    signal,
  }: { fetch?: typeof fetch; now?: Date; signal?: AbortSignal } = {},
) {
  const listing = aShareOf(symbol);
  if (!listing || !isCalendarDate(date) || date > chinaDay(now))
    throw new DataError(
      "invalid",
      "A-share sentiment needs a mainland ticker and a date not in the future in Shanghai",
      { source: "A-share retail attention" },
    );
  const today = chinaDay(now);
  const ticker = `${listing.short}${listing.code}`;
  const end = Math.min(now.getTime(), Date.parse(`${date}T23:59:59.999+08:00`));
  const start = addDays(date, -7);
  const inWindow = (row: Row) => {
    const dateTime = textOf(row.calcTime);
    if (!dateTime) return false;
    if (isCalendarDate(dateTime)) return dateTime >= start && dateTime <= date;
    const iso = chinaTime(dateTime);
    return Boolean(iso && dateTime.slice(0, 10) >= start && Date.parse(iso) <= end);
  };
  const read = async (source: string, url: string, params: Record<string, string>, init?: RequestInit) => {
    const response = await readAData(fetcher, source, url, params, signal, init);
    return decodeAData(source, signal, () => response.json());
  };
  const east = async (method: string) => {
    const data = await read(
      "Eastmoney",
      `https://emappdata.eastmoney.com/stockrank/${method}`,
      {},
      {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          appId: "appId01",
          globalId: "786e4c21-70dc-435a-93bb-38",
          marketType: "",
          srcSecurityCode: ticker,
          yearType: "5",
        }),
      },
    );
    const result = z.object({ data: records }).safeParse(data);
    if (!result.success) throw badData("Eastmoney");
    return result.data.data
      .filter(inWindow)
      .sort((a, b) => String(b.calcTime).localeCompare(String(a.calcTime)))
      .slice(0, 8);
  };
  const xueqiu = async (by: "tweet" | "follow" | "deal") => {
    const raw = await read(
      "Xueqiu",
      "https://www.xueqiu.com/service/v5/stock/screener/screen",
      { category: "CN", size: "200", order: "desc", order_by: by, only_count: "0", page: "1" },
      { headers: { "user-agent": "Mozilla/5.0" } },
    );
    const data = z.object({ error_code: z.literal(0), data: z.object({ list: records }) }).safeParse(raw);
    if (!data.success) throw badData("Xueqiu");
    const index = data.data.data.list.findIndex((row) => row.symbol === ticker);
    return index < 0 ? [] : [{ rank: index + 1, count: numberOf(data.data.data.list[index]?.[by]) }];
  };
  const baidu = async () => {
    const hour = String((now.getUTCHours() + 8) % 24);
    const data = await read("Baidu Finance", "https://finance.pae.baidu.com/selfselect/listsugrecomm", {
      bizType: "wisexmlnew",
      dsp: "iphone",
      product: "search",
      style: "tablelist",
      market: "ab",
      type: "今日",
      day: date.replaceAll("-", ""),
      hour,
      pn: "0",
      rn: "12",
      finClientType: "pc",
    });
    const parsed = z
      .object({ ResultCode: z.literal("0"), Result: z.object({ list: z.object({ body: records }) }) })
      .safeParse(data);
    if (!parsed.success) throw badData("Baidu Finance");
    const index = parsed.data.Result.list.body.findIndex(
      (row) => row.code === listing.code && row.exchange === listing.short,
    );
    return index < 0 ? [] : [{ rank: index + 1, heat: numberOf(parsed.data.Result.list.body[index]?.heat) }];
  };
  const sources: [string, () => Promise<Row[]>][] = [
    [
      "Eastmoney rank history",
      async () => (await east("getHisList")).map((r) => ({ date: r.calcTime, rank: numberOf(r.rank) })),
    ],
    [
      "Eastmoney follower profile",
      async () =>
        (await east("getHisProfileList")).map((r) => ({
          time: r.calcTime,
          new_fans: textOf(r.newUidRate),
          returning_fans: textOf(r.oldUidRate),
        })),
    ],
    ...(date === today
      ? ([
          [
            "Eastmoney intraday rank",
            async () =>
              (await east("getCurrentList")).map((r) => ({ time: r.calcTime, rank: numberOf(r.rank) })),
          ],
          [
            "Eastmoney keywords",
            async () =>
              (await east("getHotStockRankList")).map((r) => ({
                time: r.calcTime,
                concept: textOf(r.conceptName)?.slice(0, 80),
                hits: numberOf(r.hitCount),
              })),
          ],
          [
            "Eastmoney related stocks",
            async () =>
              (await east("getFollowStockRankList")).map((r) => ({
                time: r.calcTime,
                stock: textOf(r.followSrcSecurityCode),
                rate: textOf(r.rate),
              })),
          ],
          ["Xueqiu discussions (top 200)", () => xueqiu("tweet")],
          ["Xueqiu follows (top 200)", () => xueqiu("follow")],
          ["Xueqiu shared trades (top 200)", () => xueqiu("deal")],
          ["Baidu search heat (top 12)", baidu],
        ] satisfies [string, () => Promise<Row[]>][])
      : []),
  ];
  const [attention, breadth] = await Promise.all([
    Promise.all(
      sources.map(async ([source, load]) => {
        try {
          return { source, rows: await load(), error: null };
        } catch (error) {
          signal?.throwIfAborted();
          return { source, rows: [], error: errorText(error) };
        }
      }),
    ),
    scanAShares(date, 1, { fetch: fetcher, now, ...(signal ? { signal } : {}) }).then(
      ({ limit_up, limit_down, broken_percent, highest_board, score, status }) => ({
        limit_up,
        limit_down,
        broken_percent,
        highest_board,
        score,
        status,
        error: null,
      }),
      (error: unknown) => {
        signal?.throwIfAborted();
        return { error: errorText(error) };
      },
    ),
  ]);
  return { symbol: listing.key, date, attention, breadth, live_rankings_included: date === today };
}

export type AShareSentiment = Awaited<ReturnType<typeof aShareSentiment>>;
