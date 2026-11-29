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

## Campaign and speedrun (F6)

- [ ] The Hub's Campaign tab says "reading the log" (Client.txt found by itself; Steam and standalone installs).
- [ ] F6 shows the guide at the top right; entering a zone switches the steps within a second.
- [ ] A new character in The Riverbank starts the timer at 0:00; act splits appear when entering acts 2, 3, 4.
- [ ] Party members levelling do not replace your character (set your name in the Campaign tab if they do).
- [ ] Ticking a step by hand survives a restart of the app.
- [ ] 1.0 changes the campaign (new acts/zones): zones the route does not know show "Not a campaign zone".

## Loot filter

- [ ] The Filter tab finds `Documents\My Games\Path of Exile 2`; "Make the copy" writes "<name> (SoE).filter".
- [ ] The copy shows up in Options → Game → Item Filter and loads without errors.
- [ ] A Divine Orb / a valuable unique drops with the tier S style (red text, white background, sound, red beam).
- [ ] After an hourly refresh the game picks up the new tiers (re-select the filter if it does not).
- [ ] An edited block (Hide, colours) looks in game as in the preview.
- [ ] "Which block catches this item" agrees with what the game does for a few items.

## Notes, wheel, reward lists

- [ ] F7 shows the notes over the game; typing there does not reach the game; Esc / ✕ hides it.
- [ ] The board draws with the mouse while the game is running; it is saved after a restart.
- [ ] Ctrl+Space opens the wheel at the cursor; Hideout / a pattern slot / Campaign work and the game gets focus back.
- [ ] Price overlay ☰ list mode: Ctrl+D on every option of a Ritual reward window lists them best first.
- [ ] Well of Souls tab: paste a rare from the game; the options look like what the Well shows.

## Hotkeys tab and chat

- [ ] Changing a key in the Hotkeys tab and saving works at once ("The new keys work now").
- [ ] F5 in game goes to the hideout; nothing is typed when chat is already open.
- [ ] "/invite @last" on a key invites the last whisper.
