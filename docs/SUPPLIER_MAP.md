# Selected supplier map

The supplier table is unchanged. Selecting a supplier updates a zoomed map on the
right at desktop widths; on smaller screens the map stacks below the table and
selecting a supplier name brings it into view.

`GET /suppliers/{id}/location` reads the supplier's own public page and up to two
same-site contact links. It uses, in order:

1. Coordinates explicitly published in structured business data.
2. A Google map iframe published by the supplier.
3. A published street/plant address, used in a business/address map search.
4. A business-name/location search if the source is unavailable.

Published coordinates/embeds are labelled **Published location**. Address/name
searches are labelled **Maps search** and are not claimed to be an exact pin.
There is no city-center substitute, made-up offset, or model-generated coordinate.
Manufacturing-plant address blocks are preferred to corporate-office blocks.
The displayed address and source link let the buyer assess the destination.

Lookup results are cached for seven days; missing locations are cached for thirty
minutes. Public-source requests have timeouts, size limits, redirect validation,
and private-network URL rejection. Blocked sites are not bypassed.

The browser map uses the supplier's published embed or a public Google Maps
browser embed with zoom 17, plus an official Maps search URL for opening it in a
new tab. It requires no configured Maps API key. The legacy browser embed is a
best-effort external dependency, not the contracted Google Maps Embed API; its
behaviour may change. No guarantee of exact location is made for a search result.

Official Maps URL documentation:
https://developers.google.com/maps/documentation/urls/guide

Google's supported Embed API (a separate integration requiring a key):
https://developers.google.com/maps/documentation/embed/embedding-map
