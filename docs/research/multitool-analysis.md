# PoE2 MultiTool: what it is, what it does, what players dislike

Sources (2026-11-29): the installed app (`I:\MultiTool`, version 1.2.0.6/1.2.0.7, its `Resources/` and `CHANGELOG.md`),
the website poe2mt.com (home, premium, faq, economy, planner, trees, service board, speedrun, guides, crafts),
the author's video "This tool will help you in Path of Exile 2!!" (Wex, 2026-11-28, 28 min) and its comments.
The installer `MultiTool_Setup.exe` was not run.

## Facts

- Author: Wex (Polish), solo, ~9 months of work, ~3,100 users, Discord + Patreon/Patronite.
- **License: MIT** (Copyright 2026 Wex), partly derived from Lailloken's MIT code (Exile UI, the AutoHotkey PoE helper).
  Their data files can be reused with attribution; game art belongs to GGG and is not ours to redistribute.
- Tech: .NET (WPF + WebView2), Windows 10/11 x64 only, 1.8 GB installed (videos, wallpapers, artwork, 3,400 nav icons).
  EF Core + SQLite locally, DiscordRPC, a Lua bridge to Path of Building PoE2 (`PoB2Bridge/multitool_bridge.lua`,
  the same headless approach as ours), OCR for ground loot and Ritual rewards, a tier-specific updater.
- Business model: Free / Tier 1 $3 / Tier 2 $5 / Tier 3 $9 a month. **Discord authorization is required to install
  and run the app**, tiers are verified online, MT Coins, Trust, Community Shop, vouchers.

## Feature inventory (tier in brackets)

Overlays (separate always-on-top windows, hotkeys, a radial "Selection Wheel"):
- Price Checker (Free): copy an item in game, parse it, search trade with stat ranges and weights, "valuable"
  modifier rules, history of the last 10 checks, pin/compare previews, minimal layout, rune sockets, 7-day chart.
- Item Info (Free), Rune Rewards (Free), Stash Overlay (Free), Well of Souls (T1), Ritual Loot (T1, OCR + local cache).
- Regex presets and builders (Free; Tablet/Waystone/Relic builders T1); Regex Overlay with presets on Shift+1..4 at vendors.
- Campaign Overlay (T1): act/zone steps, checklist. Speedrun Timer (Free): act and area splits, PB, leaderboard.
- In-game Notes, Whiteboard, Keyboard Layout, Class/Ascendancy picker wheel (Free).
- Instilling/anoint calculator (Free; stash values T1).
- Economy Overlay, Inventory Value, Top 50 early-league investment (T1); poe.ninja heatmap (T2);
  Currency Flipping (T3); Quick Upgrade with weight profiles (T3); Compare Item vs loaded build (T3).
- Loot Filter Editor (Free): scan drops (OCR), restyle tiers, sounds, reload in game; Master Loot Filter (T2);
  automatic price-based tiers refreshed hourly (T3).
- Crafting Simulator (T2): every currency, essences, omens, desecration, fracture, catalysts, runes/soul cores,
  history and replay; Community Crafts (browse free, replay T2).
- Builds: PoB import, poe.ninja character search/import, GGG build planner link; web build planner and passive/atlas
  tree planners (share by link).
- Guides: ~85 markdown guides (EN + PL): builds, crafting, farming strategies, atlas, beginners, 1.0 "Copium" previews.
- Community: Service Board (carries, boosts, sales; Discord), Player Card/Trust, MT Coins, MTX hideout downloads (T3).
- Quality of life: chat command hotkeys (/hideout, /exit, /invite @last...), custom trade links, favourites, themes,
  window frames, wallpapers, a 78-step in-app tour.

## What players complain about (video comments)

- Must authorize Discord and join the server just to install it.
- Closed source, paid tiers on top of community work, no company behind the ToS.
- Unsigned installer (Windows SmartScreen warnings while code signing is pending).
- Bloated and overwhelming: "I just want to know the price of an item in 1 or 2 clicks", a 78-step tour.
- Windows only (people asked for Linux).

## What it does not do (our edge)

- No real build advice: it shows PoB numbers but does not rank what to change. We have the check-up, support and tree
  optimizers, gear audit, "what to replace first", measured upgrade plans.
- Its crafting simulator rolls dice; it does not compare routes by expected cost or tell what a target is worth to the
  build. Our Forge does both, on poe2db weights and poe.ninja prices.
- No free-text assistant, no AI mode.

## Where we stand (checked 2026-12-01)

Sources: all 37 feature cards and the tier table on poe2mt.com (read in the browser), the changelog up to 1.2.0.7, the
web tools, and the help files and changelog of the installed app (1.2.0.6). MultiTool itself was not run, and neither
were its web planners beyond their first screen. Our side was checked in the code, not by using every feature again.
**Yes** = the card's job with no missing part we know of. **Partly** = the main job or a substitute, with the missing
parts listed.

### The 37 feature cards

| # | MultiTool | Toolkit | Missing or different |
|---|---|---|---|
| 1 | Rune Rewards Overlay | partly | no screen scan: list mode, one Ctrl+D per reward |
| 2 | Item Info Overlay | yes | part of the price window |
| 3 | Selection Wheel | yes | |
| 4 | Class Ascendancy Picker | no | |
| 5 | Whiteboard Overlay | partly | boards are pages in the notes window, not drawing over the game; no undo/redo |
| 6 | In-game Notes | partly | no checklists, no clicks passing through to the game |
| 7 | Keyboard Layout Overlay | no | we have the hotkey editor, not the keyboard view |
| 8 | Well of Souls Overlay | partly | no screen scan of the revealed options; ours shows what can be revealed and its value for the build |
| 9 | Price Checker | partly | no weights, 7-day chart, 20% quality projection, comparing several previews, minimal mode, layout or text size, price preview on Ctrl+C, divine converter, tooltips for socketed runes; a reopened history item loses its filters |
| 10 | Stash Overlay | no | it counts what the player copies with Ctrl+C, **no screen scanning needed** |
| 11 | Add Item Trade Link | yes | "save link" in the price check |
| 12 | Custom Trade Links | yes | |
| 13 | Economy Overlay | partly | a page in the main window, no overlay; our 7-day risers and fallers are not its "Top 50 Early League Investment" |
| 14 | Inventory Value Overlay | no | values chosen stash tabs; how it reads them was not checked |
| 15 | PoE Ninja Heatmap | no | how popular passives are on the tree: poe.ninja does not allow apps to use that data |
| 16 | Currency Flipping | partly | a page, not an overlay; price gaps from past trades, no liquidity score or verdict |
| 17 | Quick Upgrade | partly | no better roll of the same unique, no ready or rarity-weighted profiles; ours measures every listing in PoB |
| 18 | Compare Item | yes | in the price window, measured in PoB |
| 19 | Community Crafts | no | needs a server |
| 20 | Instilling Calculator | partly | no values from the stash |
| 21 | Loot Filter Editor | partly | no scanning of drops, undo/redo, online filters, styling a whole category, Exceptional sockets style, or sound picker (sounds are typed as numbers) |
| 22 | Ritual Loot Overlay | partly | no screen scan: list mode |
| 23 | Crafting Simulator | partly | no Force Fracture, manual mod editing, favourites, repeated Chaos trials, granted skills and Perfect Flux, or tutorial; no Omen of Sanctification, Catalysing or Homogenising Exaltation, no alloys beyond poe2db's essence list, no augments that change the item (such as Aldur runes). It does have step replay, branches, the Hinekora's Lock preview, loading your item, and advice on the next step |
| 24 | Regex Overlay | yes | |
| 25 | Regex Building | partly | vendor gear, waystones, tablets and relics; no separate campaign builder |
| 26 | Regex Presets | partly | ready picks for gear and waystones only, and saved slots; no ready picks for tablets or relics |
| 27 | Speedrun Timer | partly | no hundredths, no 1.0 route with Acts 5 and 6, no online leaderboard |
| 28 | GGG Build Planner | no | the card only opens GGG's planner: one link |
| 29 | PoB Import | partly | no search by nickname on poe.ninja (apps may not use that data) |
| 30 | Campaign Overlay | yes | Acts 1-4 and the interludes |
| 31 | Service Board | no | needs accounts and a server |
| 32 | Player Card / Trust | no | needs accounts and a server |
| 33 | MTX Hideout Downloads | no | |
| 34 | MultiTool Tips | yes | our toolkit guide |
| 35 | Favourites | partly | links in groups; no nested folders, and no favourite tools or guides |
| 36 | Customize UI | partly | dark and light only; no wallpapers, frames, icon sets or tile layout |
| 37 | Scroll Click | no | turns mouse wheel steps into clicks: check GGG's rules before building it |

Total: 8 yes, 18 partly, 11 no.

### Outside the cards

| MultiTool | Toolkit |
|---|---|
| Web: Atlas, Breach, Delirium, Ritual, Expedition, Abyss and Temple trees, Genesis Tree, Atlas Masters | no |
| Web: Expedition pages (Remnant runes with a rune counter, rumours and Grand Expedition modifiers with a rating of your picks) | no |
| Web: Trial of the Sekhemas (boons and afflictions, rooms, relics) | no |
| Web: passive tree and build planners (from scratch, jewels, anoints, weapon sets, .build files, share links) | partly: PoB codes, the loaded build's tree, gear and gems with what-if; no .build files or share links |
| Web: streamers, vouchers, speedrun leaderboard, community and streamer builds; Discord bot | no: needs accounts or a server |
| App: about 80 guides by file name (builds, crafting, farming, 1.0 previews; help files and some loose files left out); 2 on the website | 7 short guides |
| Stash Tab Scroll (mouse wheel), Ctrl+F stash search for the item's base | no |
| Workspace tabs, searchable settings, pausing an update during a run | no |
| Settings backup | yes |

### What could be built, and from what

- **Atlas tree**: RePoE (PoE2, 0.5.5.10) lists `passive_skill_trees/Atlas.json`, also `BrequelTree` and `EndgameMap`
  (https://repoe-fork.github.io/poe2/passive_skill_trees/). Not opened yet: check the contents, positions and whether
  the special trees are in it. GGG's poe2-skilltree-export describes only the passive tree.
- **.build files**: GGG documents the format (https://www.pathofexile.com/developer/docs/game#buildplanner), JSON,
  "Version 1 (Experimental)", read from `Documents/My Games/Path of Exile 2/BuildPlanner`. The game only imports such
  files; meta gems are not supported.
- **Stash Overlay**: the Ctrl+C items we already parse, plus our prices.
- **Expedition and Sekhemas pages**: their effects need a data source. MultiTool's ratings and texts are its authors'
  work, so do not copy them from the site.
- **Screen scans** (rune rewards, Ritual, Well of Souls, drops): allowed once per key press, but they need text
  recognition (OCR), which we do not have.
- **No way now**: the passive heatmap and character search (poe.ninja's rules). **Only with a server**: community
  crafts, service board, player cards, online leaderboard.

Suggested order: (1) quick ones: undo in the filter editor and on boards, checklists in notes, a link to GGG's planner,
a 7-day chart in the price check; (2) Stash Overlay; (3) .build export; (4) Atlas tree, after checking the data;
(5) Expedition and Sekhemas pages, once there is a source; (6) Acts 5 and 6, once there is confirmed 1.0 data;
(7) screen scans.
