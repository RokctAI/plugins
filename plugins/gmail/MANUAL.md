# Gmail: manual steps

1. In the Google Cloud project used for Drive, enable the Gmail API.
2. Add the Gmail scopes to the OAuth consent screen: `https://www.googleapis.com/auth/gmail.modify` and `https://www.googleapis.com/auth/gmail.send`. gmail.modify covers reading and lets a Stick label, archive and mark mail read (sorting rules, cold email); it cannot delete mail for good. These are restricted scopes and need Google verification before production use. Listing "Send mail as" addresses (settings.sendAs.list) also works with gmail.modify, so gmail.settings.basic is not needed: Sticks never add or change aliases. The owner adds an alias (such as a juvo.app address) in Gmail settings, and once it is verified a Stick can send from it.
3. Use the same OAuth client as Google Drive. `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` must already be in occultation `production.env` (see `plugins/google_drive/MANUAL.md`).
