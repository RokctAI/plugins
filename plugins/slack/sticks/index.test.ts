import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { tools } from "./index.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

function mockFetch(body: unknown): { url: string; init: RequestInit }[] {
  const calls: { url: string; init: RequestInit }[] = [];
  globalThis.fetch = (async (
    url: string | URL | Request,
    init?: RequestInit,
  ) => {
    calls.push({ url: String(url), init: init ?? {} });
    return new Response(JSON.stringify(body), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
  return calls;
}

const ctx = { connection: { bot_token: "xoxb-1" } };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("list_channels requests public channels with a capped limit", async () => {
  const calls = mockFetch({ ok: true, channels: [] });
  await tool("slack_list_channels").run({ limit: 500 }, ctx);
  assert.match(calls[0].url, /conversations\.list\?/);
  assert.match(calls[0].url, /limit=100/);
  assert.match(calls[0].url, /types=public_channel/);
});

test("read_channel passes the channel id", async () => {
  const calls = mockFetch({ ok: true, messages: [] });
  await tool("slack_read_channel").run({ channel_id: "C1" }, ctx);
  assert.match(calls[0].url, /conversations\.history\?/);
  assert.match(calls[0].url, /channel=C1/);
});

test("post_message posts JSON with channel and text", async () => {
  const calls = mockFetch({ ok: true, ts: "1.2" });
  await tool("slack_post_message").run({ channel_id: "C1", text: "Hi" }, ctx);
  assert.equal(calls[0].init.method, "POST");
  assert.deepEqual(JSON.parse(String(calls[0].init.body)), {
    channel: "C1",
    text: "Hi",
  });
});

test("reply_thread includes thread_ts", async () => {
  const calls = mockFetch({ ok: true, ts: "1.3" });
  await tool("slack_reply_thread").run(
    { channel_id: "C1", thread_ts: "1.2", text: "Re" },
    ctx,
  );
  assert.deepEqual(JSON.parse(String(calls[0].init.body)), {
    channel: "C1",
    thread_ts: "1.2",
    text: "Re",
  });
});

test("list_users requests users.list", async () => {
  const calls = mockFetch({ ok: true, members: [] });
  await tool("slack_list_users").run({}, ctx);
  assert.match(calls[0].url, /users\.list\?/);
});

test("throws on ok:false with the Slack error code", async () => {
  mockFetch({ ok: false, error: "channel_not_found" });
  await assert.rejects(
    tool("slack_read_channel").run({ channel_id: "X" }, ctx),
    /channel_not_found/,
  );
});

test("throws when not connected", async () => {
  await assert.rejects(
    tool("slack_list_users").run({}, { connection: {} }),
    /not connected/,
  );
});
