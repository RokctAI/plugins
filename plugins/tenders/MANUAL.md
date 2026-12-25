# Tenders and grants: manual steps

No platform key and no sign-in. The owner picks what to look for on their own screen. An account that manages
more than one business picks the space at the top of that screen first: each business keeps its own picks and its own documents
(Pulsar checks the account manages it).

1. Set the site config values `opportunities_tenders_url` and `opportunities_grants_url` to the published
   opportunities feeds. Without them the Stick says the list is not set up yet.
2. Submitting a bid is never done from our platform email. A Stick sends a bid only from the owner's own connected
   mailbox (Email plugin) or on the tender portal, each after the owner taps Approve.

3. Investors (equity) are off for every business until its owner switches on "Open to investors" on the Tenders and
   grants screen. Then a Stick may suggest them, at most once in half a year, and only when the rules in
   `pulsar/equity.py` say yes. The funders are in `pulsar/equity_funders.json`, each with the pages it was read from:
   read those pages again every six months and change `checked`. Nothing is ever sent to a funder from here.

The Sticks side (the `tenders_*` tools and the portal Submit lock) is built into the Sticks engine.
