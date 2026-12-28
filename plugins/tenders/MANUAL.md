# Tenders and grants: manual steps

No platform key and no sign-in. The owner picks what to look for on their own screen. An account that manages
more than one business picks the space at the top of that screen first: each business keeps its own picks and its own documents
(Pulsar checks the account manages it).

1. Set the site config values `opportunities_tenders_url` and `opportunities_grants_url` to the published
   opportunities feeds. Without them the Stick says the list is not set up yet.
2. Submitting a bid is never done from our platform email. A Stick sends a bid only from the owner's own connected
   mailbox (Email plugin) or on the tender portal, each after the owner taps Approve.
3. A briefing is for a person: when the owner accepts a tender that has one, the project's briefing task becomes the
   owner's own (Tasks, Mine), with a reminder the morning before. The Sticks engine asks for it (`tenders.briefings`)
   after an accept and every hour, so a briefing that the listing moves is moved too.
   They can send somebody else of the business instead (`tenders.briefing_send`): the task and its reminder move to that
   person's phone. Whoever has the briefing can record it in the Sticks app. Send brings the words only, never the sound
   (`tenders.briefing_words`): a private text file on the project, and the business's Stick reads them
   (`tenders.briefings_heard`).
   What a business accepted and its Stick never planned is named by `tenders.unplanned`; the engine has each planned once.

4. A grant is offered only where the business may apply. The public list has no field for the country, so
   `pulsar/places.py` reads it from the title, the funder and the funder's web address, against the country of the
   business's Company. One for another place is left out; one that doesn't say comes last and its card says so. Articles
   on the grant list ("How do I ...?") are never offered.

5. Investors (equity) are off for every business until its owner switches on "Open to investors" on the Tenders and
   grants screen. Then a Stick may suggest them, at most once in half a year, and only when the rules in
   `pulsar/equity.py` say yes. The funders are in `pulsar/equity_funders.json`, each with the pages it was read from:
   read those pages again every six months and change `checked`. Nothing is ever sent to a funder from here.

6. The bid pack. `tenders.files` names the buyer's published files of an accepted tender, read from today's list, so a file
   added later is there; it keeps them, because a closed listing leaves the list. `tenders.business` gives what the business
   has on record for the lines of a form that only repeat a fact (never a tax PIN, a price or a declaration), and
   `tenders.paper` hands out one of the uploaded papers to who runs the business, or to a Stick that such a person asked.
   The Sticks engine opens the files, holds the checklist against them and makes the pack.

The Sticks side (the `tenders_*` tools and the portal Submit lock) is built into the Sticks engine.
