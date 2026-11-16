---
version: 1
slug: "ui-index-html"
primary_target: "ui/index.html"
related_targets: []
---

# Supplier Search: working screen (Operate)

Scope and mode: the whole web UI in `ui/`, an Operate surface. A buyer at a desk, in daylight, decides which manufacturer to contact first. Replaces the Net Banking build, which the user rejected as plain and badly placed.

Audience, job, task: Indian procurement engineer; watches a ranking of suppliers, reads the one pass for the supplier to contact, checks the evidence behind each certificate, copies the quotation request.

Chosen direction: Gate Board and Pass (user-chosen in the bolder round 4 from real screenshots). A black ranked board on the left and a boarding-pass card for the selected supplier on the right.

Unresolved: none.

## Direction contract

THESIS: A supplier search is read as a departure board plus a boarding pass: a ranking you scan, and one pass for the supplier you will contact. Refuses the white-panel dashboard, summary tiles and a detail drawer.

OWN-WORLD: Black board (#121212) with off-white type, on a warm neutral ground (#e4e4e0); the pass is white paper with dashed segment rules and a pale tear-off stub with a barcode block. B612 for names and labels, B612 Mono for numerals, codes and small caps. One amber (#ffb400, black text) is reserved for what needs the buyer: a claimed or manual-check certificate and the primary action. Verified is an inverted white tag, a problem is red. No shadows, no gradients except the barcode block.

STORY: The buyer sees the ranked board, the contact-first pass beside it, and the one amber action on the pass stub. Selecting any row changes the pass in place. Reasons and warnings sit under the board; unknowns are named on the pass.

FIRST VIEWPORT: Black top bar holding the brand, the search (field, location, button), tabs (Search, Saved searches, Reference data) and service status in mono. Below: the ranked board (rank, supplier, city, certificates, score, with filters in its header) on the left; the pass for the selected supplier on the right, with certificate legs, the unknowns segment and a stub with the amber Copy quotation request button. Under the board: why this supplier and Before you rely on this.

FORM: Gate Board and Pass, vernacular-ephemera-boarding-pass-and-gate-board, chosen by the user in re-roll round 3 (bolder), seed: 80240c291679ac2c.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
