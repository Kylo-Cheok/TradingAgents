// SPDX-License-Identifier: Apache-2.0
import { z } from "zod";
import { addDays, earlierDate, isCalendarDate } from "../contracts/index.js";
import {
  badData,
  chinaDay,
  chinaTime,
  decodeAData,
  EASTMONEY_TOKEN,
  fromCompact,
  numberOf,
  readAData,
  textOf,
} from "./a-share-http.js";
import { scanAShares } from "./a-share-scan.js";
import { aShareSentiment } from "./a-share-sentiment.js";
import type { Call, DailyBar, DailyBars, DataProvider, Instrument, Quote } from "./capabilities.js";
import { DataError } from "./errors.js";
import { aShareOf, isMainlandAlias } from "./instrument-key.js";

const SOURCE = "A-share public data";
const EAST = "Eastmoney";
const SINA = "Sina Finance";
const QUOTE = "Tencent Finance";
const eastResponse = z.object({ rc: z.literal(0), data: z.unknown() });
const eastHistory = z.object({
  code: z.string(),
  market: z.number(),
  name: z.string(),
  dktotal: z.number().optional(),
  klines: z.array(z.string()),
});
const records = z.array(z.record(z.string(), z.unknown()));
const statementsResponse = z.object({
  result: z.object({
    status: z.object({ code: z.literal(0) }),
    data: z.object({
      report_date: z.array(z.object({ date_value: z.string().regex(/^\d{8}$/), date_type: z.number() })),
      report_list: z.record(z.string(), z.object({ rCurrency: z.string().optional(), data: records })),
    }),
  }),
});

function listing(key: string) {
  const target = aShareOf(key);
  if (!target)
    throw new DataError(
      isMainlandAlias(key) ? "invalid" : "unsupported",
      `Not a supported mainland A-share equity: ${key}`,
      { source: SOURCE },
    );
  return target;
}

type Listing = ReturnType<typeof listing>;
const market = (target: Listing) => (target.venue === "XSHG" ? 1 : 0);
const securityId = (target: Listing) => `${market(target)}.${target.code}`;
const instrument = (target: Listing, name?: string): Instrument => ({
  key: target.key,
  name: name ?? target.code,
  venue: target.venue,
  currency: "CNY",
  classification: { instrument_type: "stock" },
});
function empty(source: string, key: string): DataError {
  return new DataError("no_data", `${source} has no matching data for ${key}`, { source });
}

export function aShareProvider({
  fetch: fetcher = fetch,
  now = () => new Date(),
  asOf,
}: {
  fetch?: typeof fetch;
  now?: () => Date;
  asOf?: string;
} = {}) {
  const dated = (date: string) => {
    if (asOf && date > asOf)
      throw new DataError("invalid", `This A-share scan only uses data through ${asOf}`, { source: SOURCE });
  };
  const currentOnly = () => {
    if (asOf)
      throw new DataError(
        "unsupported",
        "This source does not provide a point-in-time snapshot for a historical scan",
        { source: SOURCE },
      );
  };
  const body = async (source: string, url: string, params: Record<string, string>, signal?: AbortSignal) => {
    const res = await readAData(fetcher, source, url, params, signal);
    return decodeAData(source, signal, () => res.json());
  };
  const east = async (url: string, params: Record<string, string>, signal?: AbortSignal) => {
    const answer = eastResponse.safeParse(await body(EAST, url, { ut: EASTMONEY_TOKEN, ...params }, signal));
    if (!answer.success || answer.data.data === undefined) throw badData(EAST);
    return answer.data.data;
  };
  const daily = async (
    target: Listing,
    window: { from: string; to: string },
    call?: Call,
  ): Promise<DailyBars> => {
    const instant = now();
    const today = chinaDay(instant);
    const beforeClose = instant.getTime() < Date.parse(`${today}T15:00:00+08:00`);
    const completed = beforeClose ? addDays(today, -1) : today;
    const lastCompletedDate = earlierDate(asOf, completed) ?? completed;
    const end = earlierDate(window.to, lastCompletedDate) ?? window.to;
    const describe = (bars: DailyBar[], name?: string, earlierEnd: string | null = null): DailyBars => ({
      instrument: instrument(target, name),
      price_basis: "forward_adjusted (Eastmoney qfq); historical prices can be revised",
      bars,
      coverage: {
        from: bars[0]?.date ?? null,
        through: bars.at(-1)?.date ?? null,
        complete: null,
        missing_sessions: 0,
      },
      earlier_end: earlierEnd,
    });
    if (end < window.from) return describe([]);
    const response = await east(
      "https://push2his.eastmoney.com/api/qt/stock/kline/get",
      {
        fields1: "f1,f2,f3,f4,f5,f6",
        fields2: "f51,f52,f53,f54,f55,f56",
        secid: securityId(target),
        klt: "101",
        fqt: "1",
        beg: window.from.replaceAll("-", ""),
        end: end.replaceAll("-", ""),
      },
      call?.signal,
    );
    if (response === null) throw empty(EAST, target.key);
    const parsed = eastHistory.safeParse(response);
    if (!parsed.success || parsed.data.code !== target.code || parsed.data.market !== market(target))
      throw badData(EAST);
    const seen = new Map<string, DailyBar>();
    for (const line of parsed.data.klines) {
      const [date, open, close, high, low, volume] = line.split(",");
      if (!date || !isCalendarDate(date) || numberOf(close) === null || seen.has(date)) throw badData(EAST);
      if (date < window.from || date > end) continue;
      const lots = numberOf(volume);
      seen.set(date, {
        date,
        open: numberOf(open),
        close: numberOf(close),
        high: numberOf(high),
        low: numberOf(low),
        volume: lots === null ? null : lots * 100,
        revision: "provisional",
      });
    }
    const bars = [...seen.values()].sort((a, b) => a.date.localeCompare(b.date));
    return describe(
      bars,
      parsed.data.name,
      bars.length && (parsed.data.dktotal ?? 0) > bars.length ? addDays(window.from, -1) : null,
    );
  };
  const quote = async (symbol: string, call?: Call): Promise<Quote> => {
    const target = listing(symbol);
    currentOnly();
    const shortCode = `${target.short.toLowerCase()}${target.code}`;
    const res = await readAData(fetcher, QUOTE, `https://qt.gtimg.cn/q=${shortCode}`, {}, call?.signal);
    const raw = await decodeAData(QUOTE, call?.signal, async () =>
      new TextDecoder("gb18030").decode(await res.arrayBuffer()),
    );
    const match = /^v_([a-z0-9]+)="([^"]*)";?$/.exec(raw.trim());
    if (!match || match[1] !== shortCode) throw badData(QUOTE);
    if (!match[2]) throw empty(QUOTE, target.key);
    const r = match[2].split("~");
    if (r.length < 35 || r[2] !== target.code) throw badData(QUOTE);
    const price = numberOf(r[3]);
    if (price === null || price <= 0) throw empty(QUOTE, target.key);
    const stamp = r[30];
    const date = stamp && /^\d{14}$/.test(stamp) ? fromCompact(stamp) : undefined;
    const timestamp =
      date && stamp
        ? chinaTime(`${date} ${stamp.slice(8, 10)}:${stamp.slice(10, 12)}:${stamp.slice(12, 14)}`)
        : undefined;
    const cap = numberOf(r[45]);
    const lots = numberOf(r[6]);
    return {
      instrument: instrument(target, textOf(r[1])),
      quote_kind: "last",
      price,
      price_basis: "as traded",
      price_time: timestamp ?? null,
      session_date: timestamp ? (date ?? null) : null,
      previous_close: numberOf(r[4]),
      change: numberOf(r[31]),
      change_percent: numberOf(r[32]),
      day: {
        open: numberOf(r[5]),
        high: numberOf(r[33]),
        low: numberOf(r[34]),
        volume: lots === null ? null : lots * 100,
      },
      market_cap: cap === null ? null : cap * 100_000_000,
    };
  };
  return {
    name: SOURCE,
    capabilities: {
      aShares: {
        scan(date, max, call) {
          dated(date);
          return scanAShares(date, max, {
            fetch: fetcher,
            now: now(),
            ...(call?.signal ? { signal: call.signal } : {}),
          });
        },
        sentiment(symbol, date, call) {
          dated(date);
          return aShareSentiment(symbol, date, {
            fetch: fetcher,
            now: now(),
            ...(call?.signal ? { signal: call.signal } : {}),
          });
        },
      },
      priceHistory: {
        daily: (symbol, window, call) => daily(listing(symbol), window, call),
        dailyPair: ([a, b], window, call) => {
          const pair = [listing(a), listing(b)] as const;
          return Promise.all([daily(pair[0], window, call), daily(pair[1], window, call)]);
        },
      },
      quotes: {
        quote,
        async many(keys, call) {
          const results = await Promise.allSettled(keys.map((key) => quote(key, call)));
          call?.signal?.throwIfAborted();
          return {
            quotes: results.flatMap((result, i) =>
              result.status === "fulfilled"
                ? [{ instrument: keys[i] as string, quote: result.value, source: QUOTE }]
                : [],
            ),
            errors: results.flatMap((result, i) =>
              result.status === "rejected"
                ? [
                    {
                      instrument: keys[i] as string,
                      message: String(result.reason),
                      ...(result.reason instanceof DataError ? { kind: result.reason.kind } : {}),
                    },
                  ]
                : [],
            ),
          };
        },
      },
      profiles: {
        async profile(symbol, call) {
          const target = listing(symbol);
          currentOnly();
          const data = await east(
            "https://push2.eastmoney.com/api/qt/stock/get",
            { secid: securityId(target), fltt: "2", fields: "f57,f58,f84,f85,f116,f127" },
            call?.signal,
          );
          if (data === null) throw empty(EAST, symbol);
          const parsed = z.record(z.string(), z.unknown()).safeParse(data);
          if (!parsed.success || parsed.data.f57 !== target.code) throw badData(EAST);
          const r = parsed.data;
          return {
            instrument: instrument(target, textOf(r.f58)),
            country: "China",
            financial_currency: "CNY",
            industry: textOf(r.f127) ?? null,
            market_cap: numberOf(r.f116),
            shares_outstanding: numberOf(r.f84),
            float_shares: numberOf(r.f85),
          };
        },
      },
      statements: {
        async statement(symbol, { statement, periodType, limit, after }, call) {
          const target = listing(symbol);
          currentOnly();
          if (after && !isCalendarDate(after))
            throw new DataError("invalid", "Invalid A-share statement cursor", { source: SINA });
          if (periodType === "quarterly" && statement !== "balance_sheet")
            throw new DataError(
              "unsupported",
              "Sina interim income and cash-flow values are year-to-date, not standalone quarters; ask for annual statements",
              { source: SINA },
            );
          const report = { income_statement: "lrb", balance_sheet: "fzb", cash_flow: "llb" }[statement];
          const raw = await body(
            SINA,
            "https://quotes.sina.cn/cn/api/openapi.php/CompanyFinanceService.getFinanceReport2022",
            {
              paperCode: target.short.toLowerCase() + target.code,
              source: report,
              type: "0",
              page: "1",
              num: "1000",
            },
            call?.signal,
          );
          const answer = statementsResponse.safeParse(raw);
          if (!answer.success) throw badData(SINA);
          const data = answer.data.result.data;
          const matches = data.report_date
            .map((r) => ({ ...r, end: fromCompact(r.date_value) }))
            .filter(
              (r) =>
                isCalendarDate(r.end) &&
                (periodType !== "annual" || r.date_type === 4) &&
                (!after || r.end < after),
            )
            .sort((a, b) => b.end.localeCompare(a.end));
          const periods = matches.slice(0, limit).map((r) => {
            const report = data.report_list[r.date_value];
            if (!report) throw badData(SINA);
            const lines = report.data.flatMap((line) => {
              const label = textOf(line.item_title);
              const value = numberOf(line.item_value);
              if (!label || value === null) return [];
              // Do not assign a monetary unit to per-share or percentage figures.
              const unit = /每股/.test(label)
                ? `${report.rCurrency ?? "CNY"}/shares`
                : /率|比例/.test(label)
                  ? null
                  : (report.rCurrency ?? null);
              return [{ line: label, value, unit }];
            });
            return { period_end: r.end, lines };
          });
          return {
            instrument: instrument(target),
            succession: { registrants: [], stopsAt: [] },
            periods,
            next_cursor: matches.length > limit ? (periods.at(-1)?.period_end ?? null) : null,
          };
        },
      },
      news: {
        async articles(
          { symbol, query, since, until, limit, after, topic, eventType, sentiment, impact },
          call,
        ) {
          if (!symbol || query || after || topic || eventType || sentiment || impact)
            throw new DataError(
              "unsupported",
              "Eastmoney offers recent A-share headlines by symbol, with date filtering only",
              { source: EAST },
            );
          const target = listing(symbol);
          const cutoff = Math.min(
            now().getTime(),
            until ? Date.parse(until) : Infinity,
            asOf ? Date.parse(`${asOf}T23:59:59.999+08:00`) : Infinity,
          );
          const start = since ? Date.parse(since) : -Infinity;
          if (!(start <= cutoff))
            throw new DataError("invalid", "Invalid A-share news time range", { source: EAST });
          const param = {
            uid: "",
            keyword: target.code,
            type: ["cmsArticleWebOld"],
            client: "web",
            clientType: "web",
            clientVersion: "curr",
            param: {
              cmsArticleWebOld: {
                searchScope: "default",
                sort: "default",
                pageIndex: 1,
                pageSize: 10,
                preTag: "",
                postTag: "",
              },
            },
          };
          const response = await readAData(
            fetcher,
            EAST,
            "https://search-api-web.eastmoney.com/search/jsonp",
            { cb: "news", param: JSON.stringify(param) },
            call?.signal,
          );
          const data = await decodeAData(EAST, call?.signal, async () => {
            const text = (await response.text()).trim();
            const json = /^news\(([\s\S]*)\);?$/.exec(text)?.[1];
            if (!json) throw badData(EAST);
            return z.object({ result: z.object({ cmsArticleWebOld: records }) }).parse(JSON.parse(json));
          });
          return {
            articles: data.result.cmsArticleWebOld
              .flatMap((r) => {
                const published = chinaTime(r.date);
                const id = textOf(r.code);
                const title = textOf(r.title);
                const url = textOf(r.url);
                if (
                  !id ||
                  !title ||
                  !published ||
                  Date.parse(published) < start ||
                  Date.parse(published) > cutoff
                )
                  return [];
                return [
                  {
                    id: `eastmoney:${id}`,
                    title,
                    published_at: published,
                    time_kind: "published",
                    publisher: textOf(r.mediaName) ?? null,
                    url: url && /^https?:\/\//i.test(url) ? url : null,
                    annotations: { summary: textOf(r.content)?.slice(0, 500) ?? null },
                  },
                ];
              })
              .sort((a, b) => b.published_at.localeCompare(a.published_at))
              .slice(0, limit),
            next_cursor: null,
          };
        },
      },
    },
  } satisfies DataProvider;
}
