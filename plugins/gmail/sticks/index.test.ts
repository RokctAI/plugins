import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { tools } from "./index.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function mockFetch(body: unknown, status = 200): { url: string; init: RequestInit }[] {
  const calls: { url: string; init: RequestInit }[] = [];
  globalThis.fetch = (async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init: init ?? {} });
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
  return calls;
}

const ctx = { connection: { access_token: "tok" } };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("search caps limit and passes the query", async () => {
  const calls = mockFetch({ messages: [] });
  await tool("gmail_search").run({ query: "is:unread", limit: 500 }, ctx);
  assert.match(calls[0].url, /users\/me\/messages\?/);
  assert.match(calls[0].url, /maxResults=50/);
  assert.match(calls[0].url, /q=is%3Aunread/);
});

test("read requests the full message", async () => {
  const calls = mockFetch({ id: "m1" });
  await tool("gmail_read").run({ message_id: "m1" }, ctx);
  assert.match(calls[0].url, /\/messages\/m1\?format=full$/);
});

test("send posts a base64url RFC 2822 message", async () => {
  const calls = mockFetch({ id: "m2" });
  await tool("gmail_send").run({ to: "a@b.co", subject: "Hi", body: "Hello" }, ctx);
  assert.equal(calls[0].init.method, "POST");
  const raw = Buffer.from(JSON.parse(String(calls[0].init.body)).raw, "base64url").toString("utf8");
  assert.match(raw, /To: a@b\.co/);
  assert.match(raw, /Subject: Hi/);
  assert.match(raw, /\r\n\r\nHello$/);
});

test("throws when not connected", async () => {
  await assert.rejects(tool("gmail_search").run({ query: "x" }, { connection: {} }), /not connected/);
});

test("surfaces Gmail errors", async () => {
  mockFetch({ error: "nope" }, 401);
  await assert.rejects(tool("gmail_read").run({ message_id: "m1" }, ctx), /Gmail 401/);
});
