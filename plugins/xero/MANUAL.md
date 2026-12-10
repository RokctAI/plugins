# Xero: manual steps

1. Create a Xero developer app (web app) at developer.xero.com.
2. Add the redirect URI the platform uses for the Xero sign-in (to be set by the owner when the sign-in callback is built).
3. Request scopes `offline_access`, `accounting.transactions` and `accounting.contacts`. Confirm the granular scope names Xero currently requires for new apps before go-live.
4. Add `XERO_CLIENT_ID` and `XERO_CLIENT_SECRET` to occultation `production.env`.
5. Each person picks their organisation at sign-in (the platform stores its `tenant_id`).
