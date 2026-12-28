import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { PICTURE_BYTES, POST_CHARS, READY, tools, VIDEO_BYTES } from "./index.ts";

const realFetch = globalThis.fetch;
READY.everyMs = 1;
afterEach(() => { globalThis.fetch = realFetch; });

type Call = { url: string; init: RequestInit };
type Answer = { status?: number; body?: unknown; headers?: Record<string, string> } | Error;

/** A made-up LinkedIn: answers the calls in order and keeps them. One more call than answers is a failure. */
function linkedin(...answers: Answer[]): Call[] {
  const calls: Call[] = [];
  globalThis.fetch = (async (url: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(url), init: init ?? {} });
    const next = answers.shift();
    if (!next) throw new assert.AssertionError({ message: `one call too many: ${String(url)}` });
    if (next instanceof Error) throw next;
    return new Response(JSON.stringify(next.body ?? {}), { status: next.status ?? 200, headers: next.headers });
  }) as typeof fetch;
  return calls;
}

const inAMonth = () => Math.floor(Date.now() / 1000) + 30 * 86400;
const ctx = (more: object = {}) => ({ connection: { access_token: "tok", person_id: "p1", expires_at: inAMonth() }, ...more });
const tool = (name: string) => tools.find((t) => t.name === name)! as { write: boolean; run: (i: any, c: any) => Promise<any> };
const post = (input: object, c: object = ctx()) => tool("linkedin_post").run({ profile: "p1", text: "Hello", ...input }, c);
const sent = (call: Call) => JSON.parse(String(call.init.body));
const up = { status: 201, headers: { "X-RestLi-Id": "urn:li:share:123" } };
const place = (uploadUrl: string) => ({
  body: { value: { asset: "urn:li:digitalmediaAsset:A1", uploadMechanism: { "com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest": { uploadUrl } } } },
});

test("only posting writes, and there is nothing beside it", () => {
  assert.deepEqual(tools.map((t) => [t.name, t.write]), [["linkedin_profile", false], ["linkedin_post", true], ["linkedin_waiting", false], ["linkedin_cancel", true]]);
});

test("says whose profile it is and until when", async () => {
  const calls = linkedin({ body: { sub: "p1", name: "Ann Example", email: "ann@example.com" } });
  const out = await tool("linkedin_profile").run({}, ctx());
  assert.deepEqual([out.profile, out.name], ["p1", "Ann Example"]);
  assert.match(out.connected_until, /^\d{4}-\d\d-\d\d$/);
  assert.equal(JSON.stringify(out).includes("ann@example.com"), false);
  assert.equal(calls[0].url, "https://api.linkedin.com/v2/userinfo");
});

test("a key that belongs to somebody else is not that profile", async () => {
  linkedin({ body: { sub: "p2", name: "Bob" } });
  await assert.rejects(tool("linkedin_profile").run({}, ctx()), /connect it again/);
});

test("posts exactly the text, for everyone, as that person", async () => {
  const calls = linkedin(up);
  const text = "We did it.\n\n#work (100%) *really* <b>";
  const out = await post({ text });
  assert.deepEqual(out, { posted: true, link: "https://www.linkedin.com/feed/update/urn:li:share:123/" });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://api.linkedin.com/v2/ugcPosts");
  assert.equal((calls[0].init.headers as Record<string, string>).Authorization, "Bearer tok");
  const body = sent(calls[0]);
  assert.equal(body.author, "urn:li:person:p1");
  assert.deepEqual(body.specificContent["com.linkedin.ugc.ShareContent"], { shareCommentary: { text }, shareMediaCategory: "NONE" });
  assert.deepEqual(body.visibility, { "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC" });
});

test("connections only when asked", async () => {
  const calls = linkedin(up);
  await post({ visibility: "connections" });
  assert.deepEqual(sent(calls[0]).visibility, { "com.linkedin.ugc.MemberNetworkVisibility": "CONNECTIONS" });
});

test("a yes for one profile never posts on another", async () => {
  const calls = linkedin();
  await assert.rejects(post({ profile: "p2" }), /Another LinkedIn profile/);
  await assert.rejects(post({ profile: undefined }), /Another LinkedIn profile/);
  assert.equal(calls.length, 0);
});

test("empty, too long and unknown visibility go nowhere", async () => {
  const calls = linkedin();
  await assert.rejects(post({ text: "  \n" }), /empty/);
  await assert.rejects(post({ text: "a".repeat(POST_CHARS + 1) }), /shorter/);
  await assert.rejects(post({ visibility: "PUBLIC" }), /visibility/);
  assert.equal(calls.length, 0);
});

test("not connected, or ended, goes nowhere", async () => {
  const calls = linkedin();
  const ended = { access_token: "tok", person_id: "p1", expires_at: Math.floor(Date.now() / 1000) - 1 };
  for (const connection of [{}, { access_token: "tok" }, ended]) {
    await assert.rejects(post({}, { connection }), /not connected/);
    await assert.rejects(tool("linkedin_profile").run({}, { connection }), /not connected/);
  }
  assert.equal(calls.length, 0);
});

test("a picture is put at LinkedIn first and then named in the post", async () => {
  const calls = linkedin(place("https://api.linkedin.com/mediaUpload/x"), { status: 201 }, up);
  const asked: string[] = [];
  const picture = async (id: string) => { asked.push(id); return { bytes: new Uint8Array([1, 2, 3]), mimeType: "image/png" }; };
  await post({ picture: "art1" }, ctx({ picture }));
  assert.deepEqual(asked, ["art1"]);
  assert.equal(sent(calls[0]).registerUploadRequest.owner, "urn:li:person:p1");
  assert.equal(calls[1].init.method, "PUT");
  assert.deepEqual(calls[1].init.body, new Uint8Array([1, 2, 3]));
  const share = sent(calls[2]).specificContent["com.linkedin.ugc.ShareContent"];
  assert.deepEqual([share.shareMediaCategory, share.media], ["IMAGE", [{ status: "READY", media: "urn:li:digitalmediaAsset:A1" }]]);
});

test("the key never goes to another address with the picture", async () => {
  for (const url of ["https://linkedin.com.evil.example/x", "http://api.linkedin.com/x", "https://evil.example/linkedin.com/", "https://api.linkedin.com@evil.example/"]) {
    const calls = linkedin(place(url));
    await assert.rejects(post({ picture: "a" }, ctx({ picture: async () => ({ bytes: new Uint8Array(1), mimeType: "image/png" }) })), /did not take the picture/);
    assert.equal(calls.length, 1);
  }
});

test("a picture that isn't there, too big or of another kind stops the post", async () => {
  const calls = linkedin();
  await assert.rejects(post({ picture: "a" }), /not in this chat/);
  await assert.rejects(post({ picture: "a" }, ctx({ picture: async () => null })), /not in this chat/);
  await assert.rejects(post({ picture: "a" }, ctx({ picture: async () => ({ bytes: new Uint8Array(1), mimeType: "image/svg+xml" }) })), /JPEG, PNG and GIF/);
  await assert.rejects(post({ picture: "a" }, ctx({ picture: async () => ({ bytes: new Uint8Array(PICTURE_BYTES + 1), mimeType: "image/png" }) })), /8 MB/);
  assert.equal(calls.length, 0);
});

test("no answer never means post again", async () => {
  for (const answer of [new TypeError("fetch failed"), { status: 502 }]) {
    const calls = linkedin(answer);
    await assert.rejects(post({}), /may be up already.*Do NOT post it again/);
    assert.equal(calls.length, 1);
  }
});

test("a refusal is said in plain words, without LinkedIn's own text", async () => {
  for (const [status, words] of [[401, /connect it again/], [403, /does not let us/], [422, /same text/], [429, /today/], [400, /\(400\)/]] as const) {
    linkedin({ status, body: { message: "urn:li:person:p1 secret detail" } });
    await assert.rejects(post({}), (e: Error) => words.test(e.message) && !e.message.includes("secret detail"));
  }
});

const mp4 = async () => ({ bytes: new Uint8Array([7, 7]), mimeType: "video/mp4" });
const keeper = () => {
  const kept: { at?: string; until: number | null }[] = [];
  return { kept, keep: async (p: { at?: string; until: number | null }) => (kept.push(p), { id: "w1", at: p.at ? "Monday 11 January at 09:00" : "", text: "Hello" }) };
};

test("a post with a time is kept, not posted, and says so", async () => {
  const calls = linkedin();
  const { kept, keep } = keeper();
  const out = await post({ at: "2027-01-11T09:00" }, ctx({ keep }));
  assert.deepEqual([out.posted, out.waiting, out.goes_up], [false, "w1", "Monday 11 January at 09:00"]);
  assert.match(out.note, /Do not post it again/);
  assert.equal(kept[0].at, "2027-01-11T09:00");
  assert.ok(kept[0].until! > Date.now() / 1000);
  assert.equal(calls.length, 0);
});

test("what can't be posted is not kept either", async () => {
  const { kept, keep } = keeper();
  const at = "2027-01-11T09:00";
  linkedin();
  await assert.rejects(post({ at, text: "" }, ctx({ keep })), /empty/);
  await assert.rejects(post({ at, profile: "p2" }, ctx({ keep })), /Another LinkedIn profile/);
  await assert.rejects(post({ at, picture: "a" }, ctx({ keep, picture: async () => null })), /not in this chat/);
  await assert.rejects(post({ at }), /can't wait here/);
  assert.equal(kept.length, 0);
});

test("when it is due the very same words go up, once", async () => {
  const calls = linkedin(up);
  const { kept, keep } = keeper();
  const out = await post({ at: "2027-01-11T09:00" }, ctx({ keep, kept: true }));
  assert.equal(out.posted, true);
  assert.equal(sent(calls[0]).specificContent["com.linkedin.ugc.ShareContent"].shareCommentary.text, "Hello");
  assert.deepEqual([calls.length, kept.length], [1, 0]);
});

test("a video always goes by the waiting way, and goes up once LinkedIn has taken it in", async () => {
  const none = linkedin();
  const { keep } = keeper();
  assert.match((await post({ video: "v" }, ctx({ keep, picture: mp4 }))).goes_up, /few minutes/);
  assert.equal(none.length, 0);
  const busy = { body: { recipes: [{ status: "PROCESSING" }] } };
  const calls = linkedin(place("https://www.linkedin.com/dms-uploads/x?a=1"), { status: 200 }, busy, busy, { body: { recipes: [{ status: "AVAILABLE" }] } }, up);
  await post({ video: "v" }, ctx({ kept: true, picture: mp4 }));
  assert.deepEqual(sent(calls[0]).registerUploadRequest.recipes, ["urn:li:digitalmediaRecipe:feedshare-video"]);
  assert.equal("Authorization" in (calls[1].init.headers as object), false);
  assert.equal(calls[2].url, "https://api.linkedin.com/v2/assets/A1");
  const share = sent(calls[5]).specificContent["com.linkedin.ugc.ShareContent"];
  assert.deepEqual([share.shareMediaCategory, share.media[0].media], ["VIDEO", "urn:li:digitalmediaAsset:A1"]);
});

test("a video LinkedIn can't use, too large, of another kind or beside a picture stops the post", async () => {
  const calls = linkedin(place("https://www.linkedin.com/x"), {}, { body: { recipes: [{ status: "CLIENT_ERROR" }] } });
  await assert.rejects(post({ video: "v" }, ctx({ kept: true, picture: mp4 })), /can't use this video/);
  assert.equal(calls.length, 3);
  linkedin();
  await assert.rejects(post({ video: "v", picture: "p" }, ctx({ picture: mp4 })), /not both/);
  await assert.rejects(post({ video: "v" }, ctx({ picture: async () => ({ bytes: new Uint8Array(VIDEO_BYTES + 1), mimeType: "video/mp4" }) })), /10 MB/);
  await assert.rejects(post({ video: "v" }, ctx({ picture: async () => ({ bytes: new Uint8Array(1), mimeType: "video/quicktime" }) })), /MP4/);
});

test("without an answer before the post itself nothing is up, so a kept one may be tried again", async () => {
  const again = (e: Error & { again?: boolean }) => e.again === true && /Nothing was posted/.test(e.message);
  const picture = async () => ({ bytes: new Uint8Array(1), mimeType: "image/png" });
  linkedin(new TypeError("fetch failed"));
  await assert.rejects(post({ picture: "a" }, ctx({ kept: true, picture })), again);
  linkedin(place("https://api.linkedin.com/x"), { status: 503 });
  await assert.rejects(post({ picture: "a" }, ctx({ kept: true, picture })), again);
  // The post itself without an answer is never tried again.
  linkedin(new TypeError("fetch failed"));
  await assert.rejects(post({}, ctx({ kept: true })), (e: Error & { again?: boolean }) => e.again === undefined && /may be up/.test(e.message));
});

test("lists what waits and takes one back", async () => {
  const waiting = async () => [{ id: "w1", at: "Monday", text: "Hello" }];
  assert.deepEqual(await tool("linkedin_waiting").run({}, ctx({ waiting })), { waiting: [{ id: "w1", at: "Monday", text: "Hello" }] });
  assert.deepEqual(await tool("linkedin_waiting").run({}, ctx()), { waiting: [] });
  assert.equal((await tool("linkedin_cancel").run({ id: "w1" }, ctx({ cancel: async (id: string) => id === "w1" }))).cancelled, true);
  await assert.rejects(tool("linkedin_cancel").run({ id: "w2" }, ctx({ cancel: async () => false })), /No such post waits/);
});
