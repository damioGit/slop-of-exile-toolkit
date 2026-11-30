# Slop of Exile Toolkit: plan

Goal: one free Path of Exile 2 toolkit for the 1.0 launch that does what PoE2 MultiTool does in game (overlays, price
checks, regex, campaign, loot filter, economy, crafting) and adds what only we have: build advice measured with the
Path of Building engine, the Forge's craft routes, the gear audit and the assistant.

Principles:
- **No login, no Discord, no account, nothing behind a paywall.** Every feature works with public data.
- **Fast and simple first:** a price check is one hotkey and one glance. Advanced panels stay out of the way.
- **Within GGG's rules:** one action per key press, read the clipboard and the game's `Client.txt` log, open trade
  links. Never read game memory, inject, or automate input sequences.
- **English and Polish** from day one (`soe.i18n`), Windows first, nothing that blocks Linux later.
- Research: [docs/research/multitool-analysis.md](docs/research/multitool-analysis.md).

## Architecture

- `soe/` (kept from Slop of Exile Helper): PoB engine, knowledge base, poe2db, poe.ninja, trade, Forge, gear, advisor,
  updater, FastAPI web app. The web app stays the main window ("Hub").
- `soe/desktop/` (new): a tray app that starts the local server and owns the overlays.
  - overlay windows: `pywebview` (WebView2 on Windows), frameless, always on top; each overlay is a page of the same
    web app (`/overlay/price`, `/overlay/campaign`...).
  - global hotkeys (`keyboard`/`pynput`), configurable, one action each.
  - clipboard item capture: on the price-check hotkey send Ctrl+C to the focused game window, read the item text.
  - `Client.txt` watcher: zone changes (campaign step, speedrun splits), whispers (trade notifications).
- Packaging: `install.bat` + auto-update from this repo (as now); a signed single-file build later.

## Phases

### Phase 1: league start (before 1.0 goes live)
1. Desktop shell: tray icon, start/stop, settings, hotkey editor, overlay window manager.
2. **Price Checker** overlay (done, Ctrl+D; filter panel, pin, mod tiers, "valuable mod" stars and "what can still roll" since 2026-11-30): item text parser (all rarities, sockets, runes, corrupted, quality, implicits),
   trade search with stat ranges (the existing trade module), currency/uniques/gems from poe.ninja, history,
   pin, "valuable mods" rules, open on the trade site. Target: under 2 s from hotkey to price.
3. **Item vs my build** in the same overlay: PoB what-if of the copied item in its slot (DPS/EHP/res/attributes).
4. **Regex** (done: generator from every mod line, slots, Shift+1..4, Shift+Space overlay): presets and builders for vendors, waystones, tablets, relics.
   Shift+1..4 at a vendor/stash.
5. **Campaign + speedrun** overlay from `Client.txt` (done, F6; route data from MultiTool, MIT; finished runs are kept and compared): current zone, next steps, permanent rewards, act/area timer.
6. **Chat hotkeys** (done, Hotkeys tab edits every key): /hideout, /exit, /invite @last, /kick @last, /dnd (one key, one command).

### Phase 2: first weeks
7. Interactive **crafting simulator** (done: Simulator tab, "What next" odds per currency; values, quality, catalysts, sockets, Vaal, Hinekora's Lock and replay since 2026-11-30) on top of the Forge (apply currency step by step, history, undo), with the
   Forge's routes as its "what next" advice.
8. **Economy** (done: categories, what moves, daily price history, price gaps between currencies from GGG's exchange history): poe.ninja tables, early-league investment and flip view, price history.
9. **Loot filter editor** (done: (SoE) copy with poe.ninja tiers refreshed hourly, block editor, "which block catches this item"): read/write `.filter` files, tiers by poe.ninja price, refresh on a timer, reload.
10. **Quick Upgrade** (done: Upgrade tab; count search because weighted trade searches need a login): trade searches weighted by the build (stat weights we already compute), each result measured in PoB.

### Before 1.0: the swap framework
When 1.0 lands everything can change: tree, uniques, mods, bases, campaign, trade stats, crafting rules. One command and one
panel check every data source, rebuild what changed and report what broke (see docs/launch-1.0.md).

### Phase 3: depth
11. Passive tree planner (done: click a passive for its path and PoB gain, take/refund, copy the PoB code; atlas tree not yet: PoB has no atlas data), build import from poe.ninja (exists), PoB code export.
12. Instilling calculator (done: every notable measured in PoB, emotion prices, "what do my emotions give"), Well of Souls helper (done: options, chances and PoB value), reward windows (done without OCR: list mode in the price overlay, Ctrl+D each reward). OCR scanning of reward windows: maybe later, opt-in.
13. Notes and whiteboard overlays, selection wheel (done: F7 notes and boards, Ctrl+Space wheel, both configurable).
    Own links and a settings backup (done).
14. Guides (done: 7 short guides EN/PL and links; no 1.8 GB of videos).

### Still missing
The full comparison is at the end of docs/research/multitool-analysis.md. Next: undo in the filter editor, importing
an item into the simulator, Well of Souls and the Forge on `soe/items/rolls.py` (mods instead of lines, bases with other
limits than 3 and 3), GGG build planner files, a tray icon.

### Not doing
Service board, MT Coins / trust, Discord-gated anything, premium tiers, MTX hideout downloads, OCR loot scanning in
phase 1 (maybe later, opt-in).
