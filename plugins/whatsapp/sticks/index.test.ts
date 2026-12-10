import { afterEach, beforeEach, test } from "node:test";
import assert from "node:assert/strict";
import { tools } from "./index.ts";

const realFetch = globalThis.fetch;
const realEnv = { ...process.env };

beforeEach(() => {
  process.env.WHATSAPP_ACCESS_TOKEN = "wa-token";
  process.env.WHATSAPP_PHONE_NUMBER_ID = "hub-1";
});
afterEach(() => {
  globalThis.fetch = realFetch;
  process.env = { ...realEnv };
});

function mockFetch(body: unknown, status = 200): { url: string; init: RequestInit }[] {
  const calls: { url: string; init: RequestInit }[] = [];
  globalThis.fetch = (async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init: init ?? {} });
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
  return calls;
}

const ctx = { connection: {} };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("send_text posts a text message via the hub number", async () => {
  const calls = mockFetch({ messages: [{ id: "m1" }] });
  const out = await tool("whatsapp_send_text").run({ to: "27821234567", text: "Hello" }, ctx);
  assert.match(calls[0].url, /\/hub-1\/messages$/);
  const body = JSON.parse(String(calls[0].init.body));
  assert.equal(body.type, "text");
  assert.equal(body.text.body, "Hello");
  assert.equal(out.sent, true);
});

test("send_template sends body variables as parameters", async () => {
  const calls = mockFetch({ messages: [] });
  await tool("whatsapp_send_template").run(
    { to: "27821234567", template: "invoice_due", language: "en_US", variables: ["INV-9"] },
    ctx,
  );
  const body = JSON.parse(String(calls[0].init.body));
  assert.equal(body.type, "template");
  assert.equal(body.template.name, "invoice_due");
  assert.deepEqual(body.template.components[0].parameters, [{ type: "text", text: "INV-9" }]);
});

test("send_template without variables omits components", async () => {
  const calls = mockFetch({ messages: [] });
  await tool("whatsapp_send_template").run({ to: "1", template: "t", language: "en" }, ctx);
  const body = JSON.parse(String(calls[0].init.body));
  assert.equal("components" in body.template, false);
});

test("throws when platform keys are missing", async () => {
  delete process.env.WHATSAPP_ACCESS_TOKEN;
  await assert.rejects(tool("whatsapp_send_text").run({ to: "1", text: "x" }, ctx), /not configured/);
});

test("surfaces Meta API errors", async () => {
  mockFetch({ error: { message: "bad" } }, 400);
  await assert.rejects(tool("whatsapp_send_text").run({ to: "1", text: "x" }, ctx), /WhatsApp 400/);
});
