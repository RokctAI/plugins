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

const ctx = { connection: { access_token: "tok", realm_id: "9130" } };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("list_invoices caps limit at 100 and uses the realm", async () => {
  const calls = mockFetch({ QueryResponse: {} });
  await tool("qbo_list_invoices").run({ limit: 999 }, ctx);
  assert.match(calls[0].url, /\/v3\/company\/9130\/query\?/);
  assert.match(decodeURIComponent(calls[0].url), /maxresults 100/);
  assert.match(calls[0].url, /minorversion=65/);
});

test("get_invoice requests the invoice by id", async () => {
  const calls = mockFetch({ Invoice: { Id: "42" } });
  await tool("qbo_get_invoice").run({ id: "42" }, ctx);
  assert.match(calls[0].url, /\/9130\/invoice\/42\?/);
});

test("create_customer posts DisplayName and email", async () => {
  const calls = mockFetch({ Customer: { Id: "7" } });
  await tool("qbo_create_customer").run(
    { display_name: "Acme", email: "a@acme.co" },
    ctx,
  );
  assert.equal(calls[0].init.method, "POST");
  const body = JSON.parse(String(calls[0].init.body));
  assert.equal(body.DisplayName, "Acme");
  assert.equal(body.PrimaryEmailAddr.Address, "a@acme.co");
});

test("create_invoice maps lines to SalesItemLineDetail", async () => {
  const calls = mockFetch({ Invoice: { Id: "1" } });
  await tool("qbo_create_invoice").run(
    {
      customer_id: "7",
      lines: [{ description: "Consulting", amount: 500, item_id: "3" }],
    },
    ctx,
  );
  const body = JSON.parse(String(calls[0].init.body));
  assert.deepEqual(body.CustomerRef, { value: "7" });
  assert.equal(body.Line[0].Amount, 500);
  assert.deepEqual(body.Line[0].SalesItemLineDetail.ItemRef, { value: "3" });
});

test("throws when not connected", async () => {
  await assert.rejects(
    tool("qbo_list_customers").run({}, { connection: {} }),
    /not connected/,
  );
});

test("surfaces QuickBooks errors", async () => {
  mockFetch({ Fault: {} }, 400);
  await assert.rejects(
    tool("qbo_create_invoice").run({ customer_id: "7", lines: [] }, ctx),
    /QuickBooks 400/,
  );
});
