// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { test } from "node:test";
import { misuseOf, parse } from "../src/cli/args.js";
import { aShareProvider } from "../src/data/a-share-provider.js";
import { scanAShares } from "../src/data/a-share-scan.js";
import { DataError } from "../src/data/errors.js";
import { route } from "../src/data/router.js";
import { dataProviders } from "../src/engine/factory.js";
import { dataTools } from "../src/tools/catalog.js";
import { statementsTool } from "../src/tools/statements.js";
import { instrument } from "../src/tools/tool-text.js";

const date = "2026-06-15";
const now = () => new Date("2026-06-16T08:00:00Z");
const errorKind = (kind: DataError["kind"]) => (error: unknown) =>
  error instanceof DataError && error.kind === kind;

function fixture(handle: (url: URL) => Response | Promise<Response>): typeof fetch {
  return (async (input) => handle(new URL(String(input)))) as typeof fetch;
}

const pool = fixture((url) => {
  const path = url.pathname;
  const up = [
    { c: "600519", m: 1, n: "甲", lbc: 5, fbt: 93000, amount: 800_000_000, hybk: "白酒" },
    { c: "000001", m: 0, n: "乙", lbc: 2, fbt: 103000, amount: 200_000_000, hybk: "银行" },
  ];
  const rows = path === "/getTopicZTPool" ? up : path === "/getTopicZBPool" ? [{}] : [];
  return Response.json({ rc: 0, data: { qdate: 20260615, tc: rows.length, pool: rows } });
});

test("A-share aliases identify the same mainland listing without changing US symbols", () => {
  for (const alias of ["sh600519", "600519.sh", "600519.ss", "600519", "security:xshg:600519"]) {
    assert.equal(instrument.parse(alias), "security:XSHG:600519", alias);
  }
  assert.equal(instrument.parse("000001.SZ"), "security:XSHE:000001");
  assert.equal(instrument.parse("920002"), "security:XBSE:920002");
  assert.equal(instrument.parse("brk.b"), "BRK.B");
  assert.equal(instrument.parse("0700.HK"), "0700.HK");
  assert.equal(instrument.safeParse("XSHE:600519").success, false);
});

test("registered scan tool returns bounded candidates with source and breadth", async () => {
  const { capabilities } = route({ aShare: aShareProvider({ fetch: pool, now }) });
  const tool = dataTools(capabilities, now).find(([, t]) => t.name === "a_share_scan")?.[1];
  assert.ok(tool && tool.kind === "data");
  const response = await tool.run(tool.input.parse({ date, max_candidates: 1 }), {
    signal: new AbortController().signal,
  });
  assert.deepEqual(response.provenance.as_of, date);
  assert.deepEqual(response.payload, {
    date,
    limit_up: 2,
    limit_down: 0,
    broken: 1,
    highest_board: 5,
    broken_percent: 100 / 3,
    score: 40,
    status: "一般",
    can_screen: true,
    themes: [
      { industry: "白酒", limit_up: 1 },
      { industry: "银行", limit_up: 1 },
    ],
    candidates: [{ symbol: "security:XSHG:600519", name: "甲", industry: "白酒", boards: 5, score: 125 }],
  });
});

test("scan refuses mismatched sessions and does not convert malformed data to an empty scan", async () => {
  await assert.rejects(scanAShares("2026-06-12", 5, { fetch: pool, now: now() }), errorKind("no_data"));
  await assert.rejects(
    scanAShares(date, 5, {
      now: now(),
      fetch: fixture(() => Response.json({ rc: 0, data: { qdate: 20260615, tc: 3, pool: [] } })),
    }),
    errorKind("unavailable"),
  );
});

test("a market with more than 20 limit-down names does not return candidates", async () => {
  const result = await scanAShares(date, 5, {
    now: now(),
    fetch: fixture((url) =>
      url.pathname === "/getTopicDTPool"
        ? Response.json({
            rc: 0,
            data: { qdate: 20260615, tc: 21, pool: Array.from({ length: 21 }, () => ({})) },
          })
        : pool(url),
    ),
  });
  assert.equal(result.limit_down, 21);
  assert.equal(result.can_screen, false);
  assert.deepEqual(result.candidates, []);
});

test("historical provider blocks current snapshots and truncates even an overbroad source response", async () => {
  const requested: URL[] = [];
  const fetch = fixture((url) => {
    requested.push(url);
    return Response.json({
      rc: 0,
      data: {
        code: "600519",
        market: 1,
        name: "甲",
        klines: ["2026-06-16,10,11,12,9,10", "2026-06-15,10,10,12,9,20"],
      },
    });
  });
  const { capabilities } = route(dataProviders({ aShareAsOf: date, tauricKey: "unused", fetch }, now));
  await assert.rejects(capabilities.quotes.quote("600519"), errorKind("unsupported"));
  await assert.rejects(capabilities.profiles.profile("600519"), errorKind("unsupported"));
  await assert.rejects(capabilities.aShares.sentiment("600519", "2026-06-16"), errorKind("invalid"));
  assert.deepEqual(requested, []);
  const { data } = await capabilities.priceHistory.daily("600519.SS", {
    from: "2026-06-01",
    to: "2026-06-16",
  });
  assert.equal(requested[0]?.searchParams.get("end"), "20260615");
  assert.deepEqual(
    data.bars.map(({ date, volume, revision }) => [date, volume, revision]),
    [["2026-06-15", 2000, "provisional"]],
  );
});

test("historical A-share news stops at midnight in Shanghai, not UTC", async () => {
  const articles = [
    { code: "past", date: "2026-06-15 23:55:00", title: "Earlier" },
    { code: "next", date: "2026-06-16 00:05:00", title: "Next session" },
    { code: "unknown", date: "2026-06-15 24:00:00", title: "Invalid time" },
  ];
  const fetch = fixture(
    () => new Response(`news(${JSON.stringify({ result: { cmsArticleWebOld: articles } })});`),
  );
  const { capabilities } = route({ aShare: aShareProvider({ asOf: date, fetch, now }) });
  const { data } = await capabilities.news.articles({ symbol: "600519", limit: 5 });
  assert.deepEqual(
    data.articles.map((a) => [a.id, a.published_at]),
    [["eastmoney:past", "2026-06-15T15:55:00.000Z"]],
  );
});

test("Eastmoney news rejects a pagination cursor", async () => {
  const fetch = fixture(() => new Response('news({"result":{"cmsArticleWebOld":[]}});'));
  const { capabilities } = route({ aShare: aShareProvider({ fetch, now }) });
  await assert.rejects(
    capabilities.news.articles({ symbol: "600519", limit: 5, cursor: "next-page" }),
    errorKind("unsupported"),
  );
});

test("routing preserves a US quote in a batch that also contains a mainland security", async () => {
  const r = Array.from({ length: 53 }, () => "");
  Object.assign(r, { 1: "Mainland listing", 2: "600519", 3: "123.45", 30: "20260615150000", 45: "10.5" });
  const aShare = aShareProvider({
    fetch: fixture((url) => {
      assert.equal(url.pathname, "/q=sh600519");
      return new Response(`v_sh600519="${r.join("~")}";`);
    }),
    now,
  });
  const quote = { price: 42 };
  const yahoo = {
    name: "Yahoo",
    capabilities: {
      quotes: {
        quote: async () => quote,
        many: async () => ({ quotes: [{ instrument: "AAPL", quote }], errors: [] }),
      },
    },
  };
  const { capabilities } = route({ aShare, yahoo });
  assert.equal((await capabilities.quotes.quote("AAPL")).source, "Yahoo");
  const { data } = await capabilities.quotes.many(["600519", "AAPL"]);
  assert.deepEqual(data.errors, []);
  assert.deepEqual(
    data.quotes.map(({ instrument, quote, source }) => [instrument, quote.price, source]),
    [
      ["600519", 123.45, "Tencent Finance"],
      ["AAPL", 42, "Yahoo"],
    ],
  );
  assert.equal(data.quotes[0]?.quote.market_cap, 1_050_000_000);
});

test("historical retail attention omits live rankings and keeps identifiable partial failures", async () => {
  const calls: string[] = [];
  const fetch = fixture((url) => {
    calls.push(url.pathname);
    if (url.pathname.endsWith("getHisList"))
      return Response.json({
        data: [
          { calcTime: date, rank: 24 },
          { calcTime: "2026-06-16", rank: 99 },
        ],
      });
    if (url.pathname.endsWith("getHisProfileList")) return Response.json({}, { status: 503 });
    return pool(url);
  });
  const { capabilities } = route({ aShare: aShareProvider({ fetch, now }) });
  const { data } = await capabilities.aShares.sentiment("SH600519", date);
  assert.equal(data.live_rankings_included, false);
  assert.equal(calls.length, 5);
  assert.deepEqual(data.attention[0]?.rows, [{ date, rank: 24 }]);
  assert.match(data.attention[1]?.error ?? "", /503/);
  assert.equal(data.breadth.error, null);
});

test("Sina cumulative interim reports are not presented as standalone quarters", async () => {
  const calls: URL[] = [];
  const fetch = fixture((url) => {
    calls.push(url);
    return Response.json({
      result: {
        status: { code: 0 },
        data: {
          report_date: [
            { date_value: "20260331", date_type: 1 },
            { date_value: "20251231", date_type: 4 },
            { date_value: "20241231", date_type: 4 },
          ],
          report_list: {
            "20251231": { rCurrency: "CNY", data: [{ item_title: "营业收入", item_value: "123.4" }] },
            "20241231": { rCurrency: "CNY", data: [{ item_title: "营业收入", item_value: "100" }] },
          },
        },
      },
    });
  });
  const { capabilities } = route({ aShare: aShareProvider({ fetch, now }) });
  await assert.rejects(
    capabilities.statements.statement("600519", {
      statement: "income_statement",
      periodType: "quarterly",
      limit: 1,
    }),
    errorKind("unsupported"),
  );
  assert.equal(calls.length, 0);
  const tool = statementsTool(capabilities.statements);
  assert.ok(tool.kind === "data");
  const request = { symbol: "600519", statement: "income_statement", period_type: "annual", periods: 1 };
  const ctx = { signal: new AbortController().signal };
  const first = await tool.run(tool.input.parse(request), ctx);
  assert.equal(first.payload.periods[0]?.end, "2025-12-31");
  assert.deepEqual(first.payload.periods[0]?.lines, [{ line: "营业收入", value: 123.4, unit: "CNY" }]);
  assert.deepEqual(first.payload.succession, []);
  assert.equal(first.payload.next_cursor, "2025-12-31");
  assert.equal(calls[0]?.searchParams.get("paperCode"), "sh600519");

  const second = await tool.run(tool.input.parse({ ...request, cursor: first.payload.next_cursor }), ctx);
  assert.deepEqual(
    second.payload.periods.map((period) => period.end),
    ["2024-12-31"],
  );
  assert.equal(second.payload.next_cursor, null);
  await assert.rejects(
    tool.run(tool.input.parse({ ...request, cursor: "2025-02-30" }), ctx),
    errorKind("invalid"),
  );
  assert.equal(calls.length, 2);
});

test("CLI checks its scan-specific flags before collecting data", () => {
  const misuse = (argv: string[]) => {
    const {
      positionals: [command, ...rest],
      values,
    } = parse(argv);
    return misuseOf(command, rest, values);
  };
  assert.equal(misuse(["a-share-full-scan", "--scan-only", "--date", date]), undefined);
  assert.match(misuse(["a-share-full-scan", "--date", "2026-02-30"]) ?? "", /calendar date/);
  assert.match(misuse(["a-share-full-scan", "--max-candidates", "0"]) ?? "", /1 to 20/);
  assert.match(misuse(["a-share-full-scan", "--scan-method", "random"]) ?? "", /agent or engineered/);
  assert.match(misuse(["-p", "AAPL", "--scan-only"]) ?? "", /scan-only/);
});
