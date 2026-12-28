// Sticks side for LinkedIn: one person's own profile. Posting only: nothing here reads a feed, a comment, a message or
// another person, and nothing likes, comments or sends. The person sees every post whole and says yes to it before
// linkedin_post runs (the engine asks each time and offers no "always allow").
//
// LinkedIn has no way to hand over a post for later: PUBLISHED is the only state it takes. So a post with a time (at)
// is kept by the engine (ctx.keep) after that same yes, and the engine calls linkedin_post again at that time with the
// very same words (ctx.kept). A video goes that way too, with no time, because LinkedIn needs minutes to take one in.
type Media = { bytes: Uint8Array; mimeType: string };
/** One post that waits, as the engine lists it. at: the time as the person reads it; "" for as soon as it is ready. */
type Waiting = { id: string; at: string; text: string };
type Ctx = {
  connection: Record<string, unknown>;
  /** Hands over a picture or video that is already in this chat, by its id. The engine gives none that this person can't see. */
  picture?: (id: string) => Promise<Media | null>;
  /** Keeps this approved call and runs it at that time, or as soon as it can without one. Refuses a time after `until`. */
  keep?: (post: { at?: string; until: number | null }) => Promise<Waiting>;
  /** What this person has waiting here, and taking one off. */
  waiting?: () => Promise<Waiting[]>;
  cancel?: (id: string) => Promise<boolean>;
  /** The engine runs a kept post now. */
  kept?: boolean;
};

const API = "https://api.linkedin.com/v2";
export const POST_CHARS = 3000;
export const PICTURE_BYTES = 8 * 1024 * 1024;
export const VIDEO_BYTES = 10 * 1024 * 1024;
const PICTURES = ["image/jpeg", "image/png", "image/gif"];
const VIDEOS = ["video/mp4"];
const TIMEOUT_MS = 30_000;
/** How often and how many times LinkedIn is asked whether it has taken a video in: about four minutes. */
export const READY = { everyMs: 5_000, times: 48 };
const MAYBE_UP =
  "LinkedIn did not answer, so the post may be up already. Do NOT post it again. Ask the person to look at their LinkedIn profile first.";

function connected(ctx: Ctx): { token: string; person: string; until: number | null } {
  const token = String(ctx.connection.access_token ?? "");
  const person = String(ctx.connection.person_id ?? "");
  const until = Number(ctx.connection.expires_at) || null;
  if (!token || !person || (until !== null && until * 1000 <= Date.now())) {
    throw new Error("LinkedIn is not connected");
  }
  return { token, person, until };
}

/** What a refusal means, in words a Stick can pass on. LinkedIn's own text can hold ids, so only the status is said. */
function refused(status: number): Error {
  if (status === 401) return new Error("LinkedIn is not connected any more. The person has to connect it again.");
  if (status === 403) return new Error("LinkedIn does not let us do this for this profile. Nothing was posted.");
  if (status === 429) return new Error("LinkedIn allows no more posts from this profile today. Nothing was posted. Try tomorrow.");
  if (status === 422) return new Error("LinkedIn refused this post, often because the same text is up already. Nothing was posted.");
  return new Error(`LinkedIn refused this (${status}). Nothing was posted.`);
}

async function call(url: string, token: string | null, init: RequestInit = {}): Promise<Response> {
  return fetch(url, {
    ...init,
    redirect: "error",
    signal: AbortSignal.timeout(TIMEOUT_MS),
    headers: {
      ...(token === null ? {} : { Authorization: `Bearer ${token}`, "X-Restli-Protocol-Version": "2.0.0" }),
      ...(init.headers as Record<string, string>),
    },
  });
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** Nothing was posted and LinkedIn may well take it a little later. The engine tries a kept post again for a while. */
export class NotNow extends Error {
  readonly again = true;
}

/** A step before the post itself. When it gets no answer, nothing is up. */
async function before(url: string, token: string | null, init: RequestInit = {}): Promise<Response> {
  let res: Response;
  try {
    res = await call(url, token, init);
  } catch {
    throw new NotNow("LinkedIn did not answer. Nothing was posted.");
  }
  if (res.status >= 500) throw new NotNow(`LinkedIn has a fault just now (${res.status}). Nothing was posted.`);
  return res;
}

/** Puts the picture or video at LinkedIn and gives its id there. Nobody sees it until a post names it. */
async function upload(media: Media, kind: "image" | "video", owner: string, token: string): Promise<string> {
  const res = await before(`${API}/assets?action=registerUpload`, token, json({
    registerUploadRequest: {
      recipes: [`urn:li:digitalmediaRecipe:feedshare-${kind}`],
      owner,
      serviceRelationships: [{ relationshipType: "OWNER", identifier: "urn:li:userGeneratedContent" }],
    },
  }));
  if (!res.ok) throw refused(res.status);
  const value = ((await res.json()) as {
    value?: { asset?: string; uploadMechanism?: Record<string, { uploadUrl?: string }> };
  }).value;
  const to = value?.uploadMechanism?.["com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"]?.uploadUrl;
  // A picture takes the key along, so it only ever goes to LinkedIn itself.
  if (!value?.asset || !to || !/^https:\/\/([a-z0-9-]+\.)*linkedin\.com\//i.test(to)) {
    throw new Error(`LinkedIn did not take the ${kind === "image" ? "picture" : "video"}. Nothing was posted.`);
  }
  // LinkedIn wants a video without the key.
  const put = await before(to, kind === "image" ? token : null, {
    method: "PUT",
    headers: { "Content-Type": kind === "image" ? media.mimeType : "application/octet-stream" },
    body: media.bytes as unknown as BodyInit,
  });
  if (!put.ok) throw refused(put.status);
  if (kind === "video") await takenIn(value.asset, token);
  return value.asset;
}

/** LinkedIn works on a video before a post can show it. */
async function takenIn(asset: string, token: string): Promise<void> {
  const id = asset.split(":").pop() ?? "";
  for (let i = 0; i < READY.times; i++) {
    await new Promise((done) => setTimeout(done, READY.everyMs));
    const res = await before(`${API}/assets/${encodeURIComponent(id)}`, token);
    // LinkedIn's help doesn't say whether our three permissions may ask this. If not, a minute is what is left to give it.
    if (res.status === 403 && i + 1 >= 60_000 / READY.everyMs) return;
    if (res.status === 403) continue;
    if (!res.ok) throw refused(res.status);
    const recipes = ((await res.json()) as { recipes?: { status?: string }[] }).recipes ?? [];
    if (recipes.length && recipes.every((r) => r.status === "AVAILABLE")) return;
    if (recipes.some((r) => r.status === "CLIENT_ERROR" || r.status === "INCOMPLETE")) {
      throw new Error("LinkedIn can't use this video. Nothing was posted. Try another one.");
    }
  }
  throw new NotNow("LinkedIn is still busy with the video. Nothing was posted.");
}

type PostInput = { profile: string; text: string; picture?: string; video?: string; at?: string; visibility?: "everyone" | "connections" };

/** The picture or video of a post, read from the chat and checked. */
async function mediaOf(input: PostInput, ctx: Ctx): Promise<{ kind: "image" | "video"; media: Media } | null> {
  if (input.picture && input.video) throw new Error("LinkedIn takes a picture or a video with a post, not both. Nothing was posted.");
  const id = input.picture || input.video;
  if (!id) return null;
  const [kind, what, takes, types, most] = input.picture
    ? (["image", "picture", "JPEG, PNG and GIF pictures", PICTURES, PICTURE_BYTES] as const)
    : (["video", "video", "MP4 videos", VIDEOS, VIDEO_BYTES] as const);
  const media = (await ctx.picture?.(id)) ?? null;
  if (!media) throw new Error(`That ${what} is not in this chat. Nothing was posted.`);
  if (!types.includes(media.mimeType)) throw new Error(`LinkedIn takes ${takes}. Nothing was posted.`);
  if (media.bytes.byteLength > most) throw new Error(`The ${what} is larger than ${most / 1024 / 1024} MB. Nothing was posted.`);
  return { kind, media };
}

export const tools = [
  {
    name: "linkedin_profile",
    description:
      "Whose LinkedIn profile is connected: the name, the profile id that linkedin_post needs, and the day the connection ends. Read-only.",
    input_schema: { type: "object", properties: {} },
    write: false,
    run: async (_input: Record<string, never>, ctx: Ctx) => {
      const { token, person, until } = connected(ctx);
      const res = await call(`${API}/userinfo`, token);
      if (res.status === 401) throw refused(401);
      if (!res.ok) throw new Error(`LinkedIn could not be read (${res.status}).`);
      const me = (await res.json()) as { sub?: string; name?: string };
      if (me.sub !== person) throw new Error("LinkedIn is not connected any more. The person has to connect it again.");
      return {
        profile: person,
        name: String(me.name ?? "").trim(),
        connected_until: until === null ? null : new Date(until * 1000).toISOString().slice(0, 10),
      };
    },
  },
  {
    name: "linkedin_post",
    description:
      "Put one post on the person's OWN LinkedIn profile, now or at a time they want. They see the whole text, the picture or video and the time and say yes first, every time; changed words or another time are asked again. Call linkedin_profile first for the profile id. With a time it goes up by itself then: never set a routine or a reminder to post. Never use it for a company page, a comment or a message. Post once; when the answer is unclear, do not post again.",
    input_schema: {
      type: "object",
      properties: {
        profile: { type: "string", description: "The profile id from linkedin_profile." },
        text: { type: "string", description: `The whole post as it will read, at most ${POST_CHARS} characters. Plain text, no Markdown.` },
        picture: { type: "string", description: "Optional: the id of a picture already shown in this chat (JPEG, PNG or GIF)." },
        video: { type: "string", description: "Optional, in place of a picture: the id of a video in this chat (MP4, at most 10 MB)." },
        at: { type: "string", description: "Optional: when it goes up, in the business's own time, such as 2027-01-11T09:00. Only a time the person named or agreed to. Leave out for now." },
        visibility: { type: "string", enum: ["everyone", "connections"], description: "Who can see it. Leave out for everyone." },
      },
      required: ["profile", "text"],
    },
    write: true,
    run: async (input: PostInput, ctx: Ctx) => {
      const { token, person, until } = connected(ctx);
      // The yes was for the profile named on the card. Somebody else may have been connected since.
      if (input.profile !== person) {
        throw new Error("Another LinkedIn profile is connected than the one this post was for. Nothing was posted. Call linkedin_profile and ask again.");
      }
      const text = String(input.text ?? "");
      if (!text.trim()) throw new Error("The post is empty. Nothing was posted.");
      if (text.length > POST_CHARS) {
        throw new Error(`The post has ${text.length} characters and LinkedIn takes ${POST_CHARS}. Nothing was posted. Make it shorter.`);
      }
      if (input.visibility !== undefined && input.visibility !== "everyone" && input.visibility !== "connections") {
        throw new Error("visibility is everyone or connections. Nothing was posted.");
      }
      const author = `urn:li:person:${person}`;
      const found = await mediaOf(input, ctx);
      // The yes covered this very call with its time. The engine keeps it and calls again when it is due.
      if (!ctx.kept && (input.at || found?.kind === "video")) {
        if (!ctx.keep) throw new Error("A post can't wait here. Nothing was posted.");
        const { id, at } = await ctx.keep({ ...(input.at ? { at: input.at } : {}), until });
        return {
          posted: false,
          waiting: id,
          goes_up: at || "in a few minutes, once LinkedIn has taken the video in",
          note: "It goes up by itself and the person is told here. Do not post it again. linkedin_waiting lists it, linkedin_cancel takes it back.",
        };
      }
      const media = found && [{ status: "READY" as const, media: await upload(found.media, found.kind, author, token) }];
      let res: Response;
      try {
        res = await call(`${API}/ugcPosts`, token, json({
          author,
          lifecycleState: "PUBLISHED",
          specificContent: {
            "com.linkedin.ugc.ShareContent": {
              shareCommentary: { text },
              shareMediaCategory: found ? (found.kind === "image" ? "IMAGE" : "VIDEO") : "NONE",
              ...(media ? { media } : {}),
            },
          },
          visibility: { "com.linkedin.ugc.MemberNetworkVisibility": input.visibility === "connections" ? "CONNECTIONS" : "PUBLIC" },
        }));
      } catch {
        throw new Error(MAYBE_UP);
      }
      if (res.status >= 500) throw new Error(MAYBE_UP);
      if (!res.ok) throw refused(res.status);
      const id = res.headers.get("x-restli-id") ?? ((await res.json().catch(() => ({}))) as { id?: string }).id ?? "";
      return {
        posted: true,
        ...(/^urn:li:[a-zA-Z]+:\d+$/.test(id) ? { link: `https://www.linkedin.com/feed/update/${id}/` } : {}),
      };
    },
  },
  {
    name: "linkedin_waiting",
    description: "The LinkedIn posts this person said yes to that still wait for their time: id, time and text. Read-only.",
    input_schema: { type: "object", properties: {} },
    write: false,
    run: async (_input: Record<string, never>, ctx: Ctx) => ({ waiting: (await ctx.waiting?.()) ?? [] }),
  },
  {
    name: "linkedin_cancel",
    description:
      "Take back one LinkedIn post that still waits, when the person asks for that or wants other words or another time (then ask for the new one with linkedin_post). Take its id from linkedin_waiting. A post that is up already can only be taken off by the person, on LinkedIn.",
    input_schema: {
      type: "object",
      properties: { id: { type: "string", description: "The post's id from linkedin_waiting." } },
      required: ["id"],
    },
    write: true,
    run: async (input: { id: string }, ctx: Ctx) => {
      if (!(await ctx.cancel?.(String(input.id ?? "")))) throw new Error("No such post waits. It may be up already, or taken back. Call linkedin_waiting.");
      return { cancelled: true, note: "It does not go up." };
    },
  },
];
