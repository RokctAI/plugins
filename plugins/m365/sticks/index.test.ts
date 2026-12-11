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
    return new Response(status === 204 ? null : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
  return calls;
}

const ctx = { connection: { access_token: "tok" } };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("list_mail caps top at 50 and sends bearer token", async () => {
  const calls = mockFetch({ value: [] });
  await tool("m365_list_mail").run({ top: 500 }, ctx);
  assert.match(calls[0].url, /\$top=50/);
  assert.equal(
    (calls[0].init.headers as Record<string, string>).Authorization,
    "Bearer tok",
  );
});

test("list_events passes start and end", async () => {
  const calls = mockFetch({ value: [] });
  await tool("m365_list_events").run(
    { start: "2026-12-10T00:00:00Z", end: "2026-12-11T00:00:00Z" },
    ctx,
  );
  assert.match(calls[0].url, /calendarView\?/);
  assert.match(calls[0].url, /startDateTime=2026-12-10T00%3A00%3A00Z/);
});

test("send_mail posts a text message to the recipient", async () => {
  const calls = mockFetch({}, 202);
  const out = await tool("m365_send_mail").run(
    { to: "a@b.co", subject: "Hi", body: "Body" },
    ctx,
  );
  assert.equal(calls[0].init.method, "POST");
  const sent = JSON.parse(String(calls[0].init.body));
  assert.equal(sent.message.toRecipients[0].emailAddress.address, "a@b.co");
  assert.deepEqual(out, { sent: true });
});

test("create_event sends UTC times and attendees", async () => {
  const calls = mockFetch({ id: "e1" }, 201);
  await tool("m365_create_event").run(
    {
      subject: "Sync",
      start: "2026-12-10T09:00:00",
      end: "2026-12-10T10:00:00",
      attendees: ["x@y.co"],
    },
    ctx,
  );
  const ev = JSON.parse(String(calls[0].init.body));
  assert.equal(ev.start.timeZone, "UTC");
  assert.equal(ev.attendees[0].emailAddress.address, "x@y.co");
});

test("throws when not connected", async () => {
  await assert.rejects(
    tool("m365_list_mail").run({}, { connection: {} }),
    /not connected/,
  );
});

test("surfaces Graph errors", async () => {
  mockFetch({ error: "nope" }, 403);
  await assert.rejects(tool("m365_list_mail").run({}, ctx), /Graph 403/);
});
