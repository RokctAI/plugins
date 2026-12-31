import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { PICTURE_BYTES, POST_CHARS, TIMES, tools } from "./index.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

type Call = { url: string; init: RequestInit };
type Answer =
  { status?: number; body?: unknown; headers?: Record<string, string> } | Error;

/** A made-up LinkedIn: answers the calls in order and keeps them. One more call than answers is a failure. */
function linkedin(...answers: Answer[]): Call[] {
  const calls: Call[] = [];
  globalThis.fetch = (async (
    url: string | URL | Request,
    init?: RequestInit,
  ) => {
    calls.push({ url: String(url), init: init ?? {} });
    const next = answers.shift();
    if (!next)
      throw new assert.AssertionError({
        message: `one call too many: ${String(url)}`,
      });
    if (next instanceof Error) throw next;
    return new Response(JSON.stringify(next.body ?? {}), {
      status: next.status ?? 200,
      headers: next.headers,
    });
  }) as typeof fetch;
  return calls;
}

const inAMonth = () => Math.floor(Date.now() / 1000) + 30 * 86400;
const ctx = (more: object = {}) => ({
  connection: { access_token: "tok", person_id: "p1", expires_at: inAMonth() },
  ...more,
});
const tool = (name: string) =>
  tools.find((t) => t.name === name)! as {
    write: boolean;
    run: (i: any, c: any) => Promise<any>;
  };
const post = (input: object, c: object = ctx()) =>
  tool("linkedin_post").run({ profile: "p1", text: "Hello", ...input }, c);
const sent = (call: Call) => JSON.parse(String(call.init.body));
const up = { status: 201, headers: { "X-RestLi-Id": "urn:li:share:123" } };
const place = (uploadUrl: string) => ({
  body: {
    value: {
      asset: "urn:li:digitalmediaAsset:A1",
      uploadMechanism: {
        "com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest": {
          uploadUrl,
        },
      },
    },
  },
});

test("only posting writes, and there is nothing beside it", () => {
  assert.deepEqual(
    tools.map((t) => [t.name, t.write]),
    [
      ["linkedin_profile", false],
      ["linkedin_post", true],
    ],
  );
});

test("says whose profile it is and until when", async () => {
  const calls = linkedin({
    body: { sub: "p1", name: "Ann Example", email: "ann@example.com" },
  });
  const out = await tool("linkedin_profile").run({}, ctx());
  assert.deepEqual([out.profile, out.name], ["p1", "Ann Example"]);
  assert.match(out.connected_until, /^\d{4}-\d\d-\d\d$/);
  assert.equal(JSON.stringify(out).includes("ann@example.com"), false);
  assert.equal(calls[0].url, "https://api.linkedin.com/v2/userinfo");
});

test("a key that belongs to somebody else is not that profile", async () => {
  linkedin({ body: { sub: "p2", name: "Bob" } });
  await assert.rejects(
    tool("linkedin_profile").run({}, ctx()),
    /connect it again/,
  );
});

test("posts exactly the text, for everyone, as that person", async () => {
  const calls = linkedin(up);
  const text = "We did it.\n\n#work (100%) *really* <b>";
  const out = await post({ text });
  // LinkedIn's terms let us keep the key and the person's number only, so its own id of the post goes nowhere.
  assert.deepEqual([out.posted, Object.keys(out)], [true, ["posted", "note"]]);
  assert.equal(JSON.stringify(out).includes("123"), false);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://api.linkedin.com/v2/ugcPosts");
  assert.equal(
    (calls[0].init.headers as Record<string, string>).Authorization,
    "Bearer tok",
  );
  const body = sent(calls[0]);
  assert.equal(body.author, "urn:li:person:p1");
  assert.deepEqual(body.specificContent["com.linkedin.ugc.ShareContent"], {
    shareCommentary: { text },
    shareMediaCategory: "NONE",
  });
  assert.deepEqual(body.visibility, {
    "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC",
  });
});

test("connections only when asked", async () => {
  const calls = linkedin(up);
  await post({ visibility: "connections" });
  assert.deepEqual(sent(calls[0]).visibility, {
    "com.linkedin.ugc.MemberNetworkVisibility": "CONNECTIONS",
  });
});

test("a yes for one profile never posts on another", async () => {
  const calls = linkedin();
  await assert.rejects(post({ profile: "p2" }), /Another LinkedIn profile/);
  await assert.rejects(
    post({ profile: undefined }),
    /Another LinkedIn profile/,
  );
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
  const ended = {
    access_token: "tok",
    person_id: "p1",
    expires_at: Math.floor(Date.now() / 1000) - 1,
  };
  for (const connection of [{}, { access_token: "tok" }, ended]) {
    await assert.rejects(post({}, { connection }), /not connected/);
    await assert.rejects(
      tool("linkedin_profile").run({}, { connection }),
      /not connected/,
    );
  }
  assert.equal(calls.length, 0);
});

test("a picture is put at LinkedIn first and then named in the post", async () => {
  const calls = linkedin(
    place("https://api.linkedin.com/mediaUpload/x"),
    { status: 201 },
    up,
  );
  const asked: string[] = [];
  const picture = async (id: string) => {
    asked.push(id);
    return { bytes: new Uint8Array([1, 2, 3]), mimeType: "image/png" };
  };
  await post({ picture: "art1" }, ctx({ picture }));
  assert.deepEqual(asked, ["art1"]);
  assert.equal(sent(calls[0]).registerUploadRequest.owner, "urn:li:person:p1");
  assert.equal(calls[1].init.method, "PUT");
  assert.deepEqual(calls[1].init.body, new Uint8Array([1, 2, 3]));
  const share = sent(calls[2]).specificContent["com.linkedin.ugc.ShareContent"];
  assert.deepEqual(
    [share.shareMediaCategory, share.media],
    ["IMAGE", [{ status: "READY", media: "urn:li:digitalmediaAsset:A1" }]],
  );
});

test("the key never goes to another address with the picture", async () => {
  for (const url of [
    "https://linkedin.com.evil.example/x",
    "http://api.linkedin.com/x",
    "https://evil.example/linkedin.com/",
    "https://api.linkedin.com@evil.example/",
  ]) {
    const calls = linkedin(place(url));
    await assert.rejects(
      post(
        { picture: "a" },
        ctx({
          picture: async () => ({
            bytes: new Uint8Array(1),
            mimeType: "image/png",
          }),
        }),
      ),
      /did not take the picture/,
    );
    assert.equal(calls.length, 1);
  }
});

test("a picture that isn't there, too big or of another kind stops the post", async () => {
  const calls = linkedin();
  await assert.rejects(post({ picture: "a" }), /not in this chat/);
  await assert.rejects(
    post({ picture: "a" }, ctx({ picture: async () => null })),
    /not in this chat/,
  );
  await assert.rejects(
    post(
      { picture: "a" },
      ctx({
        picture: async () => ({
          bytes: new Uint8Array(1),
          mimeType: "image/svg+xml",
        }),
      }),
    ),
    /JPEG, PNG and GIF/,
  );
  await assert.rejects(
    post(
      { picture: "a" },
      ctx({
        picture: async () => ({
          bytes: new Uint8Array(PICTURE_BYTES + 1),
          mimeType: "image/png",
        }),
      }),
    ),
    /8 MB/,
  );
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
  for (const [status, words] of [
    [401, /connect it again/],
    [403, /does not let us/],
    [422, /same text/],
    [429, /today/],
    [400, /\(400\)/],
  ] as const) {
    linkedin({ status, body: { message: "urn:li:person:p1 secret detail" } });
    await assert.rejects(
      post({}),
      (e: Error) =>
        words.test(e.message) && !e.message.includes("secret detail"),
    );
  }
});

test("no answer for the picture means nothing was posted, and the post itself never starts", async () => {
  const picture = async () => ({
    bytes: new Uint8Array(1),
    mimeType: "image/png",
  });
  for (const answers of [
    [new TypeError("fetch failed")],
    [place("https://api.linkedin.com/x"), new TypeError("fetch failed")],
  ] as Answer[][]) {
    const many = answers.length;
    const calls = linkedin(...answers);
    await assert.rejects(
      post({ picture: "a" }, ctx({ picture })),
      /did not answer for the picture. Nothing was posted/,
    );
    assert.equal(calls.length, many);
  }
});

test("a Stick hears the end before it stops waiting", () => {
  assert.ok(TIMES.pictureMs + TIMES.postMs < 50_000);
});
