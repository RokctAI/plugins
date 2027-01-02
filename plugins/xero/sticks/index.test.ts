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

const ctx = { connection: { access_token: "tok", tenant_id: "t1" } };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("requests send the bearer token and tenant header", async () => {
  const calls = mockFetch({ Invoices: [] });
  await tool("xero_list_invoices").run({}, ctx);
  const h = calls[0].init.headers as Record<string, string>;
  assert.equal(h.Authorization, "Bearer tok");
  assert.equal(h["xero-tenant-id"], "t1");
  assert.match(calls[0].url, /\/api\.xro\/2\.0\/Invoices\?page=1$/);
});

test("unpaid_only filters on AUTHORISED status", async () => {
  const calls = mockFetch({ Invoices: [] });
  await tool("xero_list_invoices").run({ unpaid_only: true, page: 2 }, ctx);
  assert.match(decodeURIComponent(calls[0].url), /where=Status=="AUTHORISED"/);
  assert.match(calls[0].url, /page=2/);
});

test("get_invoice requests by id", async () => {
  const calls = mockFetch({ Invoices: [{ InvoiceID: "i1" }] });
  await tool("xero_get_invoice").run({ invoice_id: "i1" }, ctx);
  assert.match(calls[0].url, /\/Invoices\/i1$/);
});

test("create_invoice puts an ACCREC draft with line items", async () => {
  const calls = mockFetch({ Invoices: [{ InvoiceID: "new" }] });
  await tool("xero_create_invoice").run(
    {
      contact_id: "c1",
      lines: [
        {
          description: "Consulting",
          quantity: 2,
          unit_amount: 500,
          account_code: "200",
        },
      ],
    },
    ctx,
  );
  assert.equal(calls[0].init.method, "PUT");
  const body = JSON.parse(String(calls[0].init.body)).Invoices[0];
  assert.equal(body.Type, "ACCREC");
  assert.equal(body.Status, "DRAFT");
  assert.deepEqual(body.Contact, { ContactID: "c1" });
  assert.equal(body.LineItems[0].UnitAmount, 500);
});

test("throws when not connected", async () => {
  await assert.rejects(
    tool("xero_list_contacts").run({}, { connection: { access_token: "x" } }),
    /not connected/,
  );
});

test("surfaces Xero errors", async () => {
  mockFetch({ Message: "nope" }, 400);
  await assert.rejects(
    tool("xero_get_invoice").run({ invoice_id: "i1" }, ctx),
    /Xero 400/,
  );
});
