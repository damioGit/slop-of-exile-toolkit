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
