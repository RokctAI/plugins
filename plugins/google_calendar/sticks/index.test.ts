import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { tools } from "./index.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function mockFetch(
  body: unknown,
  status = 200,
): { url: string; init: RequestInit }[] {
  const calls: { url: string; init: RequestInit }[] = [];
  globalThis.fetch = (async (
    url: string | URL | Request,
    init?: RequestInit,
  ) => {
    calls.push({ url: String(url), init: init ?? {} });
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
  return calls;
}

const ctx = { connection: { access_token: "tok" } };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("list_events caps limit and uses the primary calendar", async () => {
  const calls = mockFetch({ items: [] });
  await tool("calendar_list_events").run(
    { start: "2026-12-10T00:00:00Z", end: "2026-12-11T00:00:00Z", limit: 500 },
    ctx,
  );
  assert.match(calls[0].url, /\/calendars\/primary\/events\?/);
  assert.match(calls[0].url, /maxResults=100/);
  assert.match(calls[0].url, /singleEvents=true/);
});

test("free_busy posts the window for the primary calendar", async () => {
  const calls = mockFetch({ calendars: {} });
  await tool("calendar_free_busy").run(
    { start: "2026-12-10T08:00:00Z", end: "2026-12-10T10:00:00Z" },
    ctx,
  );
  assert.equal(calls[0].init.method, "POST");
  assert.deepEqual(JSON.parse(String(calls[0].init.body)).items, [
    { id: "primary" },
  ]);
});

test("create_event sends summary, times and attendees", async () => {
  const calls = mockFetch({ id: "e1" });
  await tool("calendar_create_event").run(
    {
      summary: "Sync",
      start: "2026-12-10T09:00:00+02:00",
      end: "2026-12-10T10:00:00+02:00",
      attendees: ["x@y.co"],
    },
    ctx,
  );
  const ev = JSON.parse(String(calls[0].init.body));
  assert.equal(ev.summary, "Sync");
  assert.equal(ev.start.dateTime, "2026-12-10T09:00:00+02:00");
  assert.deepEqual(ev.attendees, [{ email: "x@y.co" }]);
});

test("throws when not connected", async () => {
  await assert.rejects(
    tool("calendar_list_events").run(
      { start: "a", end: "b" },
      { connection: {} },
    ),
    /not connected/,
  );
});

test("surfaces Google errors", async () => {
  mockFetch({ error: "nope" }, 403);
  await assert.rejects(
    tool("calendar_free_busy").run({ start: "a", end: "b" }, ctx),
    /Calendar 403/,
  );
});
