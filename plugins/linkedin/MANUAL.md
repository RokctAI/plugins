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
- LinkedIn's API Terms of Use, 3.1, forbid to "use the Content or the APIs to automate posting on the LinkedIn
  Services", and its AI policy wants no automated posting of AI-written text "without end user involvement". So the yes
  to each single post is fixed: no "always allow", no post while nobody is there, and none kept for a later time. Its
  API has no time to give either. The person can schedule a post in LinkedIn itself.
- 3.1 (4): words written for somebody can be changed by them first, and they are told that our privacy policy covers
  them. The question's card has the pencil, the sheet before the sign-in has the sentence.
- 4.1, 4.2: of what LinkedIn answers only the key and the person's number may be kept. So no post id and no link.
- 5.2: before the sign-in the person is told what is used, when, and how to end it, and again when the key ended.
- A video isn't taken yet: LinkedIn works on it for minutes before a post can name it (the queue has the plan).
- LinkedIn documents no way for an app to end a key early. Disconnect deletes ours; the person can also take it back
  at LinkedIn, under Settings, Data privacy, Permitted services.
