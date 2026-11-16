---
name: Supplier Search
description: A blue supplier discovery workspace with evidence cards and a synchronized location panel.
colors:
  primary: "#0755df"
  primary-deep: "#0643b0"
  ground: "#f6f8ff"
  panel: "#ffffff"
  panel-soft: "#f0f4ff"
  hairline: "#e0e7f5"
  ink: "#142440"
  muted-ink: "#5b6b84"
typography:
  body:
    fontFamily: "Segoe UI, system-ui, -apple-system, Helvetica Neue, Arial, sans-serif"
    fontSize: "15px"
    lineHeight: 1.5
rounded:
  panel: "12px"
  control: "5px"
---
# Supplier discovery workspace

The user's attached reference governs the arrangement: a compact horizontal
product/location search, supplier cards in a wide left column, and a narrower
right column with the selected supplier's map and certificate/contact profile.
Blue actions, pale blue information strips, white surfaces and fine borders make
the list easy to scan. Keep the cube identity and system sans typography.

Navigation is a 76px horizontal header with the brand at left and three existing
workspace links at right. It wraps on phones; no fixed left navigation rail.
The page has a 1336px maximum outer width and 28px desktop gutters. The results
grid uses a flexible list plus a 350px map/profile column, reducing to 300px below
960px and stacking below 740px. The right column scrolls within the viewport on
desktop. The mobile profile action scrolls to the selected supplier's map.

Cards show supplier identity, published location and website, up to four sourced
certificate status chips, and three factual fields: match score, location match,
and verified/listed certificate counts. Products and materials use extracted
facts. The footer offers certificate/profile selection and published email/call
links. A recommendation is a small Best match badge on the leading supplier.
No invented distances, delivery rates, audit badges, factory sizes or prices.

Display three cards per page. Pagination, Best match / verified certificate /
company name sorting, and existing certificate filters all work on the current
result set. Changing a filter or sort resets pagination. Card selection updates
both map and profile; active selection has a blue border and aria-current.

Keep the exact empty certificate wording No Certifications found. Certificates
retain claimed, verified and not-verified distinctions and source evidence.
The supplier map preserves its existing real-location resolver and labelled
address searches. No decorative map or fabricated exact coordinates.

No RFQ/quotation or compliance/audit workflow is introduced by this redesign.
Existing saved-search, source management, live-search progress and error states
remain functional. Button focus, disabled actions, reduced motion and mobile
stacking are required. See the final reference-led block in ui/styles.css for
the implemented tokens and components; historical CSS names remain aliases.
