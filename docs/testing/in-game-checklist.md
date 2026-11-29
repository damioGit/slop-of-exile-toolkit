# In-game checks

What tests and the browser cannot prove: run `scripts/start.bat`, start Path of Exile 2 (windowed or borderless),
go through the list, note what failed. Settings: `data/user/desktop.json`.

## Price check (Ctrl+D)

Exiled Exchange 2 uses the same key: close it (or change one of the hotkeys) before testing.

- [ ] Rare ring/amulet in the stash: the overlay opens next to the cursor in under 2 s with a price and "open on trade".
- [ ] Ctrl+Alt+C copy works: mods show tiers (P T1, S T2) in the overlay.
- [ ] Your clipboard is the same after the check as before it.
- [ ] Currency stack (e.g. 5 Exalted Orbs): price from poe.ninja times the stack.
- [ ] Unique: poe.ninja price; a unique poe.ninja does not list falls back to trade.
- [ ] Skill gem, rune, soul core, essence, waystone, tablet: a price or a clear "no price".
- [ ] Item that beats yours (build loaded in the Hub): "upgrade" with DPS/EHP; rings compare against the better slot.
- [ ] Unidentified and corrupted items: shown as such, the search keeps "corrupted".
- [ ] Esc and ✕ close the overlay; the game keeps focus (no alt-tab).
- [ ] Hotkey does nothing while another window is in front.
- [ ] Game run as administrator: do the hotkeys still work (if not, the toolkit must run as admin too).
- [ ] Two monitors / 1440p / 4K scaling: the overlay appears next to the cursor, not off screen.

## Search patterns (Shift+1..4, Shift+Space)

- [ ] Save a vendor pattern (movement speed 25+, resistances) in slot 1; at a vendor Shift+1 fills the search box and
      the right items light up, nothing else.
- [ ] The game's search accepts every pattern the builder makes (quotes, `|`, `!`, `\d`, `[2-9]`, `$`).
- [ ] Waystones: tier 15+ with rarity pattern highlights only those waystones (check that the waystone description
      text does not match by accident).
- [ ] Tablets and relics: one pattern each.
- [ ] Shift+Space shows the slot list; "Use" puts the pattern in the game's search and the game keeps focus.
- [ ] Shift+1..4 does not clash with game keybinds (flasks, skills).

## Chat (F5)

- [ ] F5 in game goes to the hideout; nothing is typed when chat is already open.
