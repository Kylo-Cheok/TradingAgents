// SPDX-License-Identifier: Apache-2.0
import { errorText, isCalendarDate } from "../contracts/index.js";
import { ANSWER_BYTES } from "../contracts/limits.js";
import { bounded } from "./bounded.js";
import { DataError } from "./errors.js";

export const EASTMONEY_TOKEN = "7eea3edcaed734bea9cbfc24409ed989";

export function numberOf(value: unknown): number | null {
  if (typeof value !== "number" && (typeof value !== "string" || !value.trim())) return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export function textOf(value: unknown): string | undefined {
  return typeof value === "string" && value.trim() ? value.trim() : undefined;
}

export function chinaDay(now: Date): string {
  return new Date(now.getTime() + 8 * 3_600_000).toISOString().slice(0, 10);
}

export function chinaTime(value: unknown): string | undefined {
  const input = textOf(value);
  if (
    !input ||
    !/^\d{4}-\d{2}-\d{2} (?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d$/.test(input) ||
    !isCalendarDate(input.slice(0, 10))
  )
    return undefined;
  const ms = Date.parse(`${input.replace(" ", "T")}+08:00`);
  return Number.isFinite(ms) ? new Date(ms).toISOString() : undefined;
}

export function fromCompact(value: string): string {
  return `${value.slice(0, 4)}-${value.slice(4, 6)}-${value.slice(6, 8)}`;
}

export function badData(source: string): DataError {
  return new DataError("unavailable", `${source} returned an unreadable or incomplete response`, { source });
}

export async function readAData(
  fetcher: typeof fetch,
  source: string,
  url: string,
  params: Record<string, string>,
  signal?: AbortSignal,
  init?: RequestInit,
): Promise<Response> {
  const deadline = AbortSignal.timeout(10_000);
  const target = new URL(url);
  target.search = new URLSearchParams(params).toString();
  try {
    const response = await fetcher(target, {
      redirect: "error",
      ...init,
      signal: signal ? AbortSignal.any([signal, deadline]) : deadline,
    });
    if (!response.ok) {
      void response.body?.cancel().catch(() => undefined);
      throw new DataError(
        response.status === 429 ? "rate_limited" : "unavailable",
        `${source}: HTTP ${response.status}`,
        {
          source,
          status: response.status,
        },
      );
    }
    return bounded(response, ANSWER_BYTES, () => badData(source));
  } catch (error) {
    signal?.throwIfAborted();
    if (error instanceof DataError) throw error;
    throw new DataError("unavailable", `${source}: ${errorText(error)}`, { source });
  }
}

export async function decodeAData<T>(
  source: string,
  signal: AbortSignal | undefined,
  body: () => Promise<T>,
): Promise<T> {
  try {
    return await body();
  } catch {
    signal?.throwIfAborted();
    throw badData(source);
  }
}
