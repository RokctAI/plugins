# Microsoft 365: manual steps

1. Register an Azure app (multi-tenant). Scopes: `offline_access Mail.ReadWrite Mail.Send Calendars.ReadWrite`.
2. Grant admin consent in each tenant that needs it.
3. Add `MS_GRAPH_CLIENT_ID` and `MS_GRAPH_CLIENT_SECRET` to occultation `production.env`.
