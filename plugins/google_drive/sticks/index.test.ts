import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { tools } from "./index.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

type Call = { url: string; init: RequestInit };

function mockFetch(
  responses: { body: unknown; text?: string; status?: number }[],
): Call[] {
  const calls: Call[] = [];
  let i = 0;
  globalThis.fetch = (async (
    url: string | URL | Request,
    init?: RequestInit,
  ) => {
    calls.push({ url: String(url), init: init ?? {} });
    const r = responses[Math.min(i++, responses.length - 1)];
    const payload = r.text ?? JSON.stringify(r.body);
    return new Response(payload, {
      status: r.status ?? 200,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
  return calls;
}

const ctx = { connection: { access_token: "tok" } };
const tool = (name: string) => tools.find((t) => t.name === name)!;

test("search escapes single quotes in the name", async () => {
  const calls = mockFetch([{ body: { files: [] } }]);
  await tool("gdrive_search_files").run({ name_contains: "O'Brien" }, ctx);
  const q = new URL(calls[0].url).searchParams.get("q");
  assert.equal(q, "name contains 'O\\'Brien' and trashed = false");
});

test("read_file exports a Google Doc as plain text", async () => {
  const calls = mockFetch([
    {
      body: { mimeType: "application/vnd.google-apps.document", name: "Notes" },
    },
    { body: null, text: "hello" },
  ]);
  const out = await tool("gdrive_read_file").run({ file_id: "f1" }, ctx);
  assert.match(calls[1].url, /\/files\/f1\/export\?mimeType=text\/plain$/);
  assert.deepEqual(out, { name: "Notes", text: "hello" });
});

test("read_file downloads binary-free text files with alt=media", async () => {
  const calls = mockFetch([
    { body: { mimeType: "text/plain", name: "a.txt" } },
    { body: null, text: "raw" },
  ]);
  await tool("gdrive_read_file").run({ file_id: "f2" }, ctx);
  assert.match(calls[1].url, /\/files\/f2\?alt=media/);
});

test("create_folder posts the folder mime type and parent", async () => {
  const calls = mockFetch([{ body: { id: "d1", name: "Invoices" } }]);
  await tool("gdrive_create_folder").run(
    { name: "Invoices", parent_id: "p1" },
    ctx,
  );
  const body = JSON.parse(String(calls[0].init.body));
  assert.equal(body.mimeType, "application/vnd.google-apps.folder");
  assert.deepEqual(body.parents, ["p1"]);
});

test("create_text_file sends a multipart body containing the content", async () => {
  const calls = mockFetch([{ body: { id: "x1", name: "a.txt" } }]);
  await tool("gdrive_create_text_file").run(
    { name: "a.txt", content: "PAYLOAD" },
    ctx,
  );
  assert.match(calls[0].url, /uploadType=multipart/);
  const body = String(calls[0].init.body);
  assert.match(body, /"name":"a\.txt"/);
  assert.match(body, /PAYLOAD/);
});

test("throws when not connected", async () => {
  await assert.rejects(
    tool("gdrive_search_files").run({ name_contains: "x" }, { connection: {} }),
    /not connected/,
  );
});
