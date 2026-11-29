# Loot filter with live prices

The toolkit never writes your own filter. It makes a copy, "<name> (SoE).filter", in the game's filter folder
(Documents\My Games\Path of Exile 2) with price tiers at the top:

| Tier | Worth | Style |
|---|---|---|
| S | 1+ divine | red text on white, sound, red beam, star on the minimap |
| A | 0.25+ divine | white on orange, orange beam |
| B | 0.05+ divine | black on yellow, yellow beam |

Currency, omens, runes, essences, soul cores and fragments are tiered by their own price; uniques by base (the most
valuable unique on that base, since the filter cannot tell uniques on one base apart). Everything else falls
through to your filter. Change the thresholds in the Filter tab.

- The tiers refresh every hour while the app runs; your edits to the copy stay.
- "Which block catches this item?": paste an item and see whether it shows, in what style, and which block does it.
- Click a block of the copy to change it: show/hide, font size, colours, sound, beam, minimap icon.
- If the game does not pick up a refresh, choose the filter again in the options.
