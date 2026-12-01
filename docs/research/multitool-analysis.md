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

### The 37 feature cards (updated after the work of 2026-12-01)

| # | MultiTool | Toolkit | Missing or different |
|---|---|---|---|
| 1 | Rune Rewards Overlay | yes | Shift+F8 reads the item names on the screen and prices them; not tried in game yet |
| 2 | Item Info Overlay | yes | part of the price window |
| 3 | Selection Wheel | yes | with an editor |
| 4 | Class Ascendancy Picker | yes | shows each ascendancy's passives |
| 5 | Whiteboard Overlay | yes | Shift+F7, undo and redo; the drawing ends with the overlay (boards in the notes are saved); main screen only |
| 6 | In-game Notes | partly | checklists and clicks that go through to the game, but the whole window at once: no checkbox-only clicks, no separate window per note |
| 7 | Keyboard Layout Overlay | partly | shows our hotkeys; keys light up only while our window is active, and hotkeys are changed in the Hotkeys tab |
| 8 | Well of Souls Overlay | partly | no reading of the revealed options from the screen; ours shows what can be revealed and its value for the build |
| 9 | Price Checker | partly | no weights (trade refuses them without a login), no moving or resizing of single sections, no larger chart window, no tooltips for socketed runes, no optional Ctrl+F stash search |
| 10 | Stash Overlay | partly | counts the player's Ctrl+C; no Ctrl+click transfers |
| 11 | Add Item Trade Link | yes | |
| 12 | Custom Trade Links | yes | |
| 13 | Economy Overlay | partly | F9; no "Top 50 Early League Investment" (needs prices of past leagues) |
| 14 | Inventory Value Overlay | no | needs the contents of stash tabs: GGG's API takes no new apps now |
| 15 | PoE Ninja Heatmap | no | poe.ninja does not allow apps to use that data |
| 16 | Currency Flipping | partly | a part of the economy page and overlay; no score or verdict (it would suggest a certainty the data does not have) |
| 17 | Quick Upgrade | partly | better copies of the same unique and a minimum item rarity; three goals instead of weight profiles |
| 18 | Compare Item | yes | measured in PoB |
| 19 | Community Crafts | no | needs a server |
| 20 | Instilling Calculator | partly | no values from the stash |
| 21 | Loot Filter Editor | partly | undo and redo, whole sections, sound list, followed filters and extra sockets; no scanning of drops into tiers, no review of changes in a followed filter |
| 22 | Ritual Loot Overlay | partly | the window shows icons without names: list mode with Ctrl+D |
| 23 | Crafting Simulator | partly | no granted skills and Perfect Flux, no augments that change the item, no alloys beyond poe2db's essence list, and not the three omens without a published definition (Sanctification, Catalysing and Homogenising Exaltation); a short how-to instead of an interactive tutorial |
| 24 | Regex Overlay | yes | |
| 25 | Regex Building | yes | the campaign has ready sets instead of its own builder; unique tablet names are not in the list |
| 26 | Regex Presets | yes | |
| 27 | Speedrun Timer | partly | hundredths from the log; no Acts 5 and 6 yet, no online leaderboard |
| 28 | GGG Build Planner | yes | a link, and .build files are saved and opened too |
| 29 | PoB Import | partly | no search by nickname on poe.ninja (apps may not use that data) |
| 30 | Campaign Overlay | yes | Acts 1-4 and the interludes; Acts 5 and 6 after 1.0 |
| 31 | Service Board | no | needs accounts and a server |
| 32 | Player Card / Trust | no | needs accounts and a server |
| 33 | MTX Hideout Downloads | no | no source we may pass on |
| 34 | MultiTool Tips | yes | our guides |
| 35 | Favourites | partly | pages, simulator bases and folders in folders for links; not single guides |
| 36 | Customize UI | partly | light and dark, four accent colours, text size and a wallpaper; no frames, icon sets or tile layout |
| 37 | Scroll Click | no | left out on purpose: GGG's published rules neither allow nor forbid wheel clicks, and it is the player's account |

Total: 14 yes, 16 partly, 7 no (it was 8, 18 and 11).

### Outside the cards

| MultiTool | Toolkit |
|---|---|
| Web: Atlas, Breach, Delirium, Ritual, Expedition, Abyss and Temple trees, Genesis Tree | yes; 8 Genesis nodes have no description in the data |
| Web: Atlas Masters | no: no data source found |
| Web: Expedition pages | partly: rewards by their runes and price, what each rune does, remnant and logbook mods, islands; no rumours (not on poe2db), and the player's own marks instead of a tier list |
| Web: Trial of the Sekhemas | yes |
| Web: passive tree and build planners | partly: new builds, .build files both ways, PoB codes to share, what-if; gear is not built from nothing here, and there are no share links |
| Web: streamers, vouchers, speedrun leaderboard, community builds; Discord bot | no: needs accounts or a server |
| App: about 80 guides by file name; 2 on the website | 9 short guides |
| Stash Tab Scroll | no: left out with Scroll Click |
| Workspace tabs, searchable settings | no |
| Pausing an update during a run | not needed: ours only installs when the player clicks |
| Settings backup | yes |

### Still open

- **Acts 5 and 6**: 1.0 starts on 11 December 2026 (Pacific time). No full, confirmed list of their areas was found; add
  the route from the game's own area ids, never from a guess (docs/launch-1.0.md).
- **Top 50 at league start**: possible after our own price history covers a league start.
- **Inventory value and character import**: when GGG takes new API apps again.
- **Scroll Click**: only if GGG says it is allowed.
- **No way now**: the passive heatmap and character search (poe.ninja's rules). **Only with a server**: community
  crafts, service board, player cards, online leaderboard.
