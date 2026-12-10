# Google Calendar: manual steps

1. In the Google Cloud project used for Drive, enable the Google Calendar API.
2. Add the Calendar scope (`https://www.googleapis.com/auth/calendar`) to the OAuth consent screen. This is a sensitive scope and needs Google verification for production use.
3. Use the same OAuth client as Google Drive. `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` must already be in occultation `production.env` (see `plugins/google_drive/MANUAL.md`).
