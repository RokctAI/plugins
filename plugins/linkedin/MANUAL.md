# LinkedIn: manual steps

Without the two keys of step 5 the plugin doesn't show anywhere, so nothing here is urgent.

1. At developer.linkedin.com the owner makes an app for Sticks Platforms. It needs the company's own LinkedIn page, a
   privacy policy address and a logo. LinkedIn's API terms are the owner's to read and accept, never a session's.
2. In the app, **Products**: add "Share on LinkedIn" and "Sign In with LinkedIn using OpenID Connect". Both are open to
   every app. No other product: company pages need LinkedIn's own approval and are not built.
3. In the app, **Auth**: the redirect address is `https://platform.usesticks.com/api/method/api.connectors.oauth_callback`.
4. The permissions are `openid`, `profile` and `w_member_social`. More would end the keys people already gave.
5. The owner puts `LINKEDIN_CLIENT_ID` and `LINKEDIN_CLIENT_SECRET` into occultation `production.env` by hand. The
   secret never goes through a chat, an issue or a pull request. They reach the server with its next update.

What to know (LinkedIn's documentation, read 2026-12-28):

- A key lasts 60 days and LinkedIn gives no refresh token to apps like ours: the person connects again after that.
- At most 150 calls a day for one person and 100,000 for the app. A post is one call, with a picture three.
- LinkedIn's API terms forbid automating posts, and its AI policy wants the person to see and change AI-written text
  first. So the yes to each single post is fixed, with its words, its picture or video and its time: no "always allow".
- LinkedIn takes a post only to put it up now; its API has no time to give. A post with a time waits on our own server
  after that yes, can be taken back until then, and goes up once. The terms say no word about a post a person made and
  timed; other apps do the same for personal profiles. If LinkedIn ever objects, posts go up on the yes alone.
- A video is an MP4 of at most 10 MB (what a chat takes) and goes up a few minutes after the yes: LinkedIn works on it
  first. Whether our permissions may ask LinkedIn how far it is isn't in its help; without that we give it a minute.
- LinkedIn documents no way for an app to end a key early. Disconnect deletes ours; the person can also take it back
  at LinkedIn, under Settings, Data privacy, Permitted services.
