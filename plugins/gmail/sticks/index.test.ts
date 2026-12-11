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

/** Answers by URL pattern, so a tool that makes several calls can be tested. */
function routeFetch(routes: Array<[RegExp, unknown]>): { url: string; init: RequestInit }[] {
  const calls: { url: string; init: RequestInit }[] = [];
  globalThis.fetch = (async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init: init ?? {} });
    const hit = routes.find(([re]) => re.test(String(url)));
    if (!hit) throw new Error(`no route for ${url}`);
    return new Response(JSON.stringify(hit[1]), { status: 200, headers: { "Content-Type": "application/json" } });
  }) as typeof fetch;
  return calls;
}

const meta = (id: string, headers: Record<string, string>, labelIds: string[] = []) => ({
  id,
  labelIds,
  payload: { headers: Object.entries(headers).map(([name, value]) => ({ name, value })) },
});

test("sort labels (making the label), archives and marks read in one batch", async () => {
  const calls = routeFetch([
    [/\/labels$/, { labels: [{ id: "L1", name: "Invoices" }] }],
    [/batchModify/, {}],
  ]);
  const out = await tool("gmail_sort").run({ message_ids: ["a", "b"], label: "cold email", archive: true, mark_read: true }, ctx);
  const batch = calls.find((c) => c.url.endsWith("batchModify"))!;
  const body = JSON.parse(String(batch.init.body));
  assert.deepEqual(body.ids, ["a", "b"]);
  assert.deepEqual(body.removeLabelIds, ["INBOX", "UNREAD"]);
  assert.equal(calls.filter((c) => c.url.endsWith("/labels") && c.init.method === "POST").length, 1);
  assert.equal(out.sorted, 2);
});

test("sort refuses when told to do nothing", async () => {
  routeFetch([]);
  await assert.rejects(tool("gmail_sort").run({ message_ids: ["a"] }, ctx), /say what to do/);
});

test("sort is not a write (nothing is lost); unsubscribe is", () => {
  assert.equal(tool("gmail_sort").write, false);
  assert.equal(tool("gmail_unsubscribe").write, true);
});

test("senders groups by address, counts unread, notes unsubscribe, drops one-offs", async () => {
  routeFetch([
    [/messages\?/, { messages: [{ id: "1" }, { id: "2" }, { id: "3" }] }],
    [/messages\/1\?/, meta("1", { From: "News <n@shop.co>", "List-Unsubscribe": "<https://shop.co/u>" }, ["UNREAD"])],
    [/messages\/2\?/, meta("2", { From: "n@shop.co" })],
    [/messages\/3\?/, meta("3", { From: "Ann <ann@x.co>" })],
  ]);
  const out = await tool("gmail_senders").run({}, ctx);
  assert.deepEqual(out, [{ sender: "n@shop.co", from: "News <n@shop.co>", count: 2, unread: 1, message_id: "1", unsubscribe: true }]);
});

test("unsubscribe posts one-click when offered and archives the sender's inbox mail", async () => {
  const calls = routeFetch([
    [/messages\/m1\?/, meta("m1", { From: "<n@shop.co>", "List-Unsubscribe": "<mailto:u@shop.co>, <https://shop.co/u?x=1>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click" })],
    [/^https:\/\/shop\.co\/u/, {}],
    [/\/labels$/, { labels: [{ id: "LU", name: "Unsubscribed by Stick" }] }],
    [/messages\?q=/, { messages: [{ id: "a" }, { id: "b" }] }],
    [/batchModify/, {}],
  ]);
  const out = await tool("gmail_unsubscribe").run({ message_id: "m1", owner_words: "unsubscribe me from shop.co", archive_all: true }, ctx);
  assert.equal(out.status, "unsubscribed");
  assert.equal(out.archived, 2);
  const post = calls.find((c) => c.url.startsWith("https://shop.co/u"))!;
  assert.equal(post.init.body, "List-Unsubscribe=One-Click");
});

test("unsubscribe without one-click hands back the link, or the mailto", async () => {
  routeFetch([[/messages\/m1\?/, meta("m1", { From: "a@b.co", "List-Unsubscribe": "<https://b.co/u>" })]]);
  assert.deepEqual(await tool("gmail_unsubscribe").run({ message_id: "m1", owner_words: "please unsubscribe" }, ctx), { status: "open_link", sender: "a@b.co", link: "https://b.co/u" });
  routeFetch([[/messages\/m2\?/, meta("m2", { From: "a@b.co", "List-Unsubscribe": "<mailto:u@b.co>" })]]);
  assert.equal((await tool("gmail_unsubscribe").run({ message_id: "m2", owner_words: "opt out of these" }, ctx)).status, "send_email");
});

test("awaiting reply keeps only threads the owner wrote last", async () => {
  routeFetch([
    [/messages\?/, { messages: [{ id: "s1", threadId: "t1" }, { id: "s2", threadId: "t2" }, { id: "s3", threadId: "t1" }] }],
    [/threads\/t1\?/, { messages: [meta("x", { From: "c@c.co" }), meta("s1", { To: "c@c.co", Subject: "Quote", Date: "Mon" }, ["SENT"])] }],
    [/threads\/t2\?/, { messages: [meta("s2", {}, ["SENT"]), meta("r", { From: "d@d.co" }, ["INBOX"])] }],
  ]);
  const out = await tool("gmail_awaiting_reply").run({}, ctx);
  assert.deepEqual(out, [{ thread_id: "t1", message_id: "s1", to: "c@c.co", subject: "Quote", sent: "Mon" }]);
});

test("'organize my inbox' never unsubscribes, and nothing is fetched", async () => {
  const calls = routeFetch([]);
  for (const words of ["organize my inbox", "clean up my emails", "sort my mail", "tidy my inbox please"]) {
    await assert.rejects(tool("gmail_unsubscribe").run({ message_id: "m1", owner_words: words }, ctx), /did not ask to unsubscribe/);
  }
  assert.equal(calls.length, 0);
});

test("unsubscribing adds the sender's email to the undo list label", async () => {
  const calls = routeFetch([
    [/messages\/m1\?/, meta("m1", { From: "n@shop.co", "List-Unsubscribe": "<https://shop.co/u>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click" })],
    [/^https:\/\/shop\.co\/u/, {}],
    [/\/labels$/, { labels: [{ id: "LU", name: "Unsubscribed by Stick" }] }],
    [/batchModify/, {}],
  ]);
  await tool("gmail_unsubscribe").run({ message_id: "m1", owner_words: "Unsubscribe me from shop.co" }, ctx);
  const body = JSON.parse(String(calls.find((c) => c.url.endsWith("batchModify"))!.init.body));
  assert.deepEqual(body, { ids: ["m1"], addLabelIds: ["LU"] });
});

test("undo list shows sender and date; undo restores archived mail and clears the label", async () => {
  routeFetch([
    [/messages\?q=label/, { messages: [{ id: "m1" }] }],
    [/messages\/m1\?/, meta("m1", { From: "News <n@shop.co>", Date: "Thu, 10 Dec 2026" })],
  ]);
  assert.deepEqual(await tool("gmail_unsubscribed").run({}, ctx), [{ message_id: "m1", sender: "n@shop.co", date: "Thu, 10 Dec 2026" }]);
  const calls = routeFetch([
    [/messages\/m1\?/, meta("m1", { From: "n@shop.co" })],
    [/\/labels$/, { labels: [{ id: "LU", name: "Unsubscribed by Stick" }] }],
    [/messages\?q=from/, { messages: [{ id: "a" }, { id: "m1" }] }],
    [/batchModify/, {}],
  ]);
  const out = await tool("gmail_undo_unsubscribe").run({ message_id: "m1" }, ctx);
  assert.equal(out.restored, 2);
  const body = JSON.parse(String(calls.find((c) => c.url.endsWith("batchModify"))!.init.body));
  assert.deepEqual(body, { ids: ["m1", "a"], addLabelIds: ["INBOX"], removeLabelIds: ["LU"] });
});

const sendAs = {
  sendAs: [
    { sendAsEmail: "ray@gmail.com", isPrimary: true, isDefault: true },
    { sendAsEmail: "Ray@Juvo.app", displayName: "Ray at Juvo", verificationStatus: "accepted" },
    { sendAsEmail: "pending@juvo.app", verificationStatus: "pending" },
  ],
};

test("send-as lists the own address and verified aliases only", async () => {
  routeFetch([[/settings\/sendAs$/, sendAs]]);
  assert.deepEqual(await tool("gmail_send_as").run({}, ctx), [
    { email: "ray@gmail.com", name: "", default: true },
    { email: "ray@juvo.app", name: "Ray at Juvo", default: false },
  ]);
});

test("send from a verified alias sets the From header", async () => {
  const calls = routeFetch([[/settings\/sendAs$/, sendAs], [/messages\/send$/, { id: "x" }]]);
  await tool("gmail_send").run({ to: "a@b.co", subject: "Hi", body: "Hello", from: "ray@juvo.app" }, ctx);
  const send = calls.find((c) => c.url.endsWith("/messages/send"))!;
  const raw = Buffer.from(JSON.parse(String(send.init.body)).raw, "base64url").toString("utf8");
  assert.match(raw, /^From: "Ray at Juvo" <ray@juvo\.app>\r\n/);
});

test("send refuses a from address that is not verified", async () => {
  const calls = routeFetch([[/settings\/sendAs$/, sendAs]]);
  await assert.rejects(tool("gmail_send").run({ to: "a@b.co", subject: "Hi", body: "x", from: "pending@juvo.app" }, ctx), /not a verified send-as/);
  assert.equal(calls.some((c) => c.url.endsWith("/messages/send")), false);
});
