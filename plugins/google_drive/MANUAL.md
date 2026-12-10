# Google Drive: manual steps

1. Create a Google OAuth client in Google Cloud and enable the Drive API.
2. Verify the OAuth consent screen for the full Drive scope (`https://www.googleapis.com/auth/drive`). Google requires verification for this restricted scope.
3. Add `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` to occultation `production.env`. `GOOGLE_API_KEY` and `GOOGLE_MAPS_API_KEY` cannot be used for this.
