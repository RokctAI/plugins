# Slack: manual steps

1. Create a Slack app with bot scopes `channels:read`, `channels:history`, `chat:write`, `users:read`.
2. Install the app to each workspace.
3. Add `SLACK_CLIENT_ID` and `SLACK_CLIENT_SECRET` to occultation `production.env`.
4. Invite the bot to each channel it must read or post in. Private channels are not listed.
