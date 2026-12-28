import { test } from "node:test";
import assert from "node:assert/strict";
import { tools } from "./index.ts";

type Call = { cmd: string; args: Record<string, unknown> };

function bridge(reply: unknown = { status: "ok", results: [] }) {
  const calls: Call[] = [];
  const ctx = {
    connection: {},
    pulsar: {
      call: async (cmd: string, args: Record<string, unknown>) => {
        calls.push({ cmd, args });
        return reply;
      },
    },
  };
  return { calls, ctx };
}

const tool = (name: string) => tools.find((t) => t.name === name)!;

test("list tools call the Sage namespace with a capped limit", async () => {
  const { calls, ctx } = bridge();
  await tool("sage_list_customers").run({ query: "Helios", limit: 500 }, ctx);
  assert.equal(calls[0].cmd, "api.connectors.sage.customers");
  assert.deepEqual(calls[0].args, { query: "Helios", limit: 100 });
});

test("unpaid_only maps to 1 or 0", async () => {
  const { calls, ctx } = bridge();
  await tool("sage_list_invoices").run({ unpaid_only: true }, ctx);
  await tool("sage_list_invoices").run({}, ctx);
  assert.equal(calls[0].args.unpaid_only, 1);
  assert.equal(calls[1].args.unpaid_only, 0);
});

test("create_invoice passes lines through to the Pulsar cmd", async () => {
  const { calls, ctx } = bridge({ status: "created" });
  const lines = [{ description: "Water", quantity: 2, unit_price: 8.5 }];
  await tool("sage_create_invoice").run(
    { customer_id: 5, lines, reference: "PO-1" },
    ctx,
  );
  assert.equal(calls[0].cmd, "api.connectors.sage.create_invoice");
  assert.equal(calls[0].args.customer_id, 5);
  assert.deepEqual(calls[0].args.lines, lines);
});

test("Pulsar error status becomes a thrown error", async () => {
  const { ctx } = bridge({
    status: "error",
    message: "Sage is not connected.",
  });
  await assert.rejects(
    tool("sage_get_invoice").run({ invoice_id: 1 }, ctx),
    /Sage is not connected/,
  );
});

test("throws when the Pulsar bridge is missing", async () => {
  await assert.rejects(
    tool("sage_list_suppliers").run({}, { connection: {} }),
    /Pulsar bridge/,
  );
});
