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

const ctx = { connection: {} };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("send_text posts a text message via the hub number", async () => {
  const calls = mockFetch({ messages: [{ id: "m1" }] });
  const out = await tool("whatsapp_send_text").run(
    { to: "27821234567", text: "Hello" },
    ctx,
  );
  assert.match(calls[0].url, /\/hub-1\/messages$/);
  const body = JSON.parse(String(calls[0].init.body));
  assert.equal(body.type, "text");
  assert.equal(body.text.body, "Hello");
  assert.equal(out.sent, true);
});

test("send_template sends body variables as parameters", async () => {
  const calls = mockFetch({ messages: [] });
  await tool("whatsapp_send_template").run(
    {
      to: "27821234567",
      template: "invoice_due",
      language: "en_US",
      variables: ["INV-9"],
    },
    ctx,
  );
  const body = JSON.parse(String(calls[0].init.body));
  assert.equal(body.type, "template");
  assert.equal(body.template.name, "invoice_due");
  assert.deepEqual(body.template.components[0].parameters, [
    { type: "text", text: "INV-9" },
  ]);
});

test("send_template without variables omits components", async () => {
  const calls = mockFetch({ messages: [] });
  await tool("whatsapp_send_template").run(
    { to: "1", template: "t", language: "en" },
    ctx,
  );
  const body = JSON.parse(String(calls[0].init.body));
  assert.equal("components" in body.template, false);
});

test("throws when platform keys are missing", async () => {
  delete process.env.WHATSAPP_ACCESS_TOKEN;
  await assert.rejects(
    tool("whatsapp_send_text").run({ to: "1", text: "x" }, ctx),
    /not configured/,
  );
});

test("surfaces Meta API errors", async () => {
  mockFetch({ error: { message: "bad" } }, 400);
  await assert.rejects(
    tool("whatsapp_send_text").run({ to: "1", text: "x" }, ctx),
    /WhatsApp 400/,
  );
});

test("send_file sends a PDF as a document with its name, and a picture inline", async () => {
  const calls = mockFetch({ messages: [{ id: "m2" }] });
  await tool("whatsapp_send_file").run(
    {
      to: "27821234567",
      link: "https://x.test/files/Report%20Q4.pdf",
      caption: "Q4",
    },
    ctx,
  );
  let body = JSON.parse(String(calls[0].init.body));
  assert.equal(body.type, "document");
  assert.equal(body.document.filename, "Report Q4.pdf");
  assert.equal(body.document.caption, "Q4");
  await tool("whatsapp_send_file").run(
    { to: "27821234567", link: "https://x.test/chart.png" },
    ctx,
  );
  body = JSON.parse(String(calls[1].init.body));
  assert.equal(body.type, "image");
  assert.equal(body.image.link, "https://x.test/chart.png");
  await assert.rejects(() =>
    tool("whatsapp_send_file").run(
      { to: "1", link: "http://x.test/a.pdf" },
      ctx,
    ),
  );
});
