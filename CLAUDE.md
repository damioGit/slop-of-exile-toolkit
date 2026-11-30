# Slop of Exile Toolkit

PoE2 toolkit for 1.0: in-game overlays (price checker, regex, campaign, loot filter...) plus the build optimizer on the Path of Building (PoE2) engine. No login, no paywall. Research on PoE2 MultiTool: docs/research/multitool-analysis.md. Plan: [PLAN.md](PLAN.md). Setup and API: [README.md](README.md).
The user writes in casual Polish; answer in Polish.

## Answering build questions (MCP server `soe`)

When the user pastes a build code or asks about their build, use the `soe` tools. Never quote DPS, EHP or stat changes from memory; every number must come from a tool call.

1. `load_build` with the code, then `build_overview`. Note the main skill, the active weapon set, the passive point budget, enemy resistances and the config, especially `enemyIsBoss`.
   For "what should I improve?" start with `checkup` (set goal weights from what the player says). On a full tree, use `rank_respec` to find points to move.
   For "what should I change?" use `improvement_plan` (~1 min), or the parts on their own: `optimize_supports` (~25 s), `optimize_tree` (~10–30 s), `stat_weights` (what to look for on gear). Tell the player it takes a moment.
   Gear: "which item do I replace first?" → `gear_audit` (each slot vs a realistic rare for the character's level). "What is this item worth / should I exalt, chaos, annul or fracture it?" → `item_analysis` (value of every mod, currency odds and prices). "How do I craft a better X?" → `craft_plan` (base, essence, exalts, odds, cost of one try). "How do I craft a base with mods X, Y, Z (cheapest / surest)?" → `craft_pool` then `craft_routes` (routes compared by chance per try and expected cost).
   Items: "I like unique X" → `try_unique`; "best unique for this slot" → `rank_uniques`; "what to craft / how to improve this item" → `mod_upgrades` (per mod, with essences) and `ideal_item` (the ceiling); odds of hitting mods → `craft_odds`. Crafting odds use the real spawn weights, mod families, essences and desecrated mods from poe2db (`soe poe2db sync`, saved in data/poe2db); a base without a poe2db page falls back to equal weights, say so then.
   Synergies: `suggest_combos` shows what the build creates and feeds on, payoffs, enablers, and **config conditions that nothing in the build creates**. Mention those first, because they mean the DPS shown is optimistic.
   Real items: `find_upgrade(slot, wanted_mod, budget_divine)` searches the official trade site, keeps the current item's key mods, and prices and measures every listing in PoB. Use it before suggesting gear the player has to buy, and say plainly when nothing in budget beats the current item.
   Gear mod suggestions are ranked by a typical (middle tier) roll. The best roll is shown apart with its odds. Never present a top-tier mod as a budget option.
   Prices: `price_check` (poe.ninja, current league, never guessed). Uniques, lineage supports, essences, Uncut Skill Gem and Exalted-based craft odds carry prices in their results. Quote them with the league and say that unlisted means unknown, not free.
   Ask for the player's budget and pass `budget_divine` to `optimize_supports` / `improvement_plan`. If `current_supports_that_lower_the_score` is not empty, ask why the player uses those supports before suggesting a swap.
   For a free-text player question ("I can't one-shot X, how do I hit harder with Y?") call `ask` first: it picks the skill and goal (one-shot = average hit, not DPS) and returns a measured to-do list.
   When PoB cannot calculate something (`not_calculated`, `unsupported`, a support that does not apply, a unique effect) or the KB has no answer, look it up before answering: WebSearch/WebFetch on poe2db.tw (exact mod values, skill types, support rules) or public guides (poe2wiki.net blocks automated reading). Then explain how it works in THIS build, in plain words. Never answer only "PoB doesn't model it".
   Optimizer gains are PoB numbers under the current config. Before recommending, check what each gain depends on, for example Ferocity needs frenzy charges, Stand and Deliver needs enemies within 2 m, and lineage supports (unique names) are rare. Show the bundle result (`all_together`) as the honest total, because single gains do not add up.
   Read the `notes` in tool results: they explain empty changes (inactive weapon set, mechanics PoB does not calculate, conditions switched off).
2. Look things up with `kb_*`: gem text, supports for a skill, unique mods, which mods can roll on a slot. Patch-specific details (numbers, what a unique does) come from the KB, not from memory.
3. Measure before recommending:
   - passives: `rank_passives` (gain per point), then `whatif_passives` for specific nodes
   - gear: `get_item` gives the current item text; edit it or paste a trade item into `whatif_item`
   - gems, config, level, combinations: `try_changes` (rolled back automatically)
   - only `apply_changes` when the user wants the change kept; give them the new `build_code`
4. In the answer:
   - give before → after with the % change
   - say what each number depends on, for example "against enemies within 2 m", "while affected by Herald of Ice", "vs Pinnacle boss config"
   - flag the trade-offs: DPS vs EHP, resistances dropping below cap, attribute requirements, spirit
   - order suggestions by impact per cost (passive points, currency, gem swaps)
5. Known limits:
   - mod spawn weights come from poe2db, not PoB; desecration odds assume revealed options draw normal and desecrated mods alike (poe2db does not say how often)
   - skills with conditional uptime are calculated as PoB's config says; check `build_config` before calling something "free DPS"

## Development

- Tests: `.venv/Scripts/python -m pytest` (needs `vendor/` from `scripts/fetch_pob.py` and nothing else)
- The knowledge base is built by `soe kb build` into `data/kb.sqlite` (gitignored)
- Only `soe/engine/lua/soe_api.lua` and `kb_export.lua` touch PoB internals. When updating PoB (`POB_VERSION`), fix those first
- Lua table fields named `items`/`keys`/`values` must be read as `tbl["items"]` from Python (lupa)
- Write files with the Write tool, not bash heredocs: the Bash tool here mangles long heredocs
- The running web app holds the player's own build (saved in `data/user/last_session.json`, restored on start). Never load a build into it from the terminal: test on another port (`SOE_LAST_BUILD` pointing at a scratch file)
- AI mode of the web assistant: `soe/web/ai.py` runs Claude Code headless (`claude -p`, the player's own login) with the soe MCP tools
- Desktop app: `soe/desktop/app.py` (`soe desktop`, started by `scripts/start.bat`): runs the web app on 8770, the Hub window and the overlays (pywebview, pages `/overlay/<name>`), global hotkeys (`keyboard`), clipboard item capture. Settings in `data/user/desktop.json`. Hotkeys act only while the game is in front; one key press, one action (GGG rules). Test with `SOE_DESKTOP_SETTINGS` pointing at a scratch file with another port.
- Price check: `soe/items/parse.py` (game item text) and `soe/prices/pricecheck.py` (poe.ninja, trade search, build impact), overlay `soe/web/static/overlay-price.html`. The price window never takes the keyboard (focus=False), so everything in it must work with the mouse. The player's filters name rows of `search_rows` by index. Rare and magic weapons are searched by class and DPS, not by base; without a known trade category the base always stays. "Valuable mod" stars: `soe/prices/rules.py` (`SOE_PRICE_RULES`)
- What can still roll: `soe/items/rolls.py`. A copied line is not a mod (hybrids are two lines, equal stats are added up, some lines can be a prefix or a suffix), so never count lines: `explain` finds every set of mods that gives the item's lines, and answers are one number when the sets agree, a range when they do not, none when nothing explains the item. Mod limits come from `affix_limits(base)` (a Dusk Amulet has 4 and 2), not from a fixed 3. tests/test_rolls.py crafts random items and checks that the truth is always among the answers
- Links: `soe/links.py` (https only, `SOE_LINKS_FILE`), page `links.html`. Settings backup: `soe/backup.py`; a new file with the player's settings goes into `backup.files()`, paths of this computer into `backup.LOCAL`
- Never run two pytest processes at once: they share `.pytest-tmp/run` and break each other with PermissionError
- Game log: `soe/game/logwatch.py` (finds and tails Client.txt), `soe/game/campaign.py` (route, steps, speedrun, finished runs; data in `soe/game/data`, MIT from MultiTool, keep NOTICE.md), `soe/game/service.py` (one watcher per app). `SOE_LOGWATCH=0` and `SOE_GAME_STATE` keep tests off the real log.
- Notes and boards: `soe/notes.py` (data/user/notes.json, `SOE_NOTES_FILE`), page `notes.html` (F7 overlay with ?float=1); quick action wheel `wheel.html` (settings key "wheel"); guides `soe/guides/<id>.<en|pl>.md` (every guide in both languages), page `guides.html`
- Well of Souls: `soe/items/wellofsouls.py` (options a bone can reveal, chance among 3, PoB value against the same item without the mod), page `wellofsouls.html`. Price overlay list mode compares reward windows.
- Instilling: `soe/items/instill.py` (recipes from PoB's tree.json, emotion item names by strength, PoB what-if without path), page `instill.html`
- Quick Upgrade: `soe/prices/quickupgrade.py` (stat weights limited to mods that roll on the slot, a trade "count" group plus the current item's key mods, every listing measured in PoB). Anonymous trade refuses "weight" groups and many filters; it retries with fewer.
- Loot filter: `soe/lootfilter/` (filterfile: parse/match/write, round-trips the player's files byte for byte; tiers: poe.ninja section between BEGIN/END markers; service: never writes the player's filter, only "<name> (SoE).filter"; `SOE_FILTER_SETTINGS`), page `lootfilter.html`, hourly refresh in the desktop app
- Economy: `soe/prices/economy.py` (GGG and poe.ninja tables, movers among items that trade, price gaps between currencies, daily snapshots in data/prices/<league>/history.jsonl), page `economy.html`
- Craft simulator: `soe/items/simulator.py` (one item, currency step by step on the Forge's pool, undo, `advice()` = odds of one step per currency), page `simulator.html`, API `/api/sim/*`. Everything a step can change is listed in `STATE` (undo, replay, branches) and is replaced, never changed in place; mods on an item are copies with their own `vals`. A rule no source states goes into `assumptions()` (shown to the player), never in as a fact; unknown numbers are left out. Hinekora's Lock: the preview and the real step use the same dice (`_dice`)
- poe2db mod texts: lines of one mod are split by " / " (like PoB's); send them to PoB as separate lines. Raise `FORMAT` in `soe/kb/poe2db.py` when the parsed pages change, so saved copies are fetched again
- Knowledge base format: raise `SCHEMA_VERSION` in `soe/kb/build.py` when tables or exported fields change; the updater then rebuilds it (within its 6 h check, or at once with `soe kb build`). Code that reads a new table must also work without it
- Sites that refuse automated access or show a bot check (poe2wiki.net, poe.ninja's pages, mobalytics): use another source. Never get around the check, also not through the player's browser
- Search patterns: `soe/regex/` (mod lines per context, builder, catalog, slots in data/user/regex.json, `SOE_REGEX_FILE`)
- Look: `soe/web/static/soe.css` holds the tokens (dark default, `data-theme="light"`) and shared components for every page; fonts are local in static/fonts (Cinzel, Alegreya Sans, OFL). New pages link `/static/soe.css` after their own <style>; overlays over the game use `<html class="float">`.
- Icons: game items stand for features (`soe/web/ui_icons.py`: one map for tabs, page titles, overlays, the wheel). The art is GGG's: fetched from poe2db at run time into data/icons (gitignored), shown in inventory-cell frames (`span.ico`, `.has-icon` in soe.css). Never commit game art.
- Startup work (restore the last build, updater, icon warm-up) runs in the server's startup hook, so `soe web` and the desktop app behave the same.
- Web app: `soe/web/app.py` (FastAPI over the same `Session`) + `soe/web/static/index.html` (one file, no build step). Run `soe web`; API docs at /api/docs
- Languages: the repo, docs and UI are English; the UI has a PL/EN switch (default: the browser's language). Player-facing text is a pair: `t("English", "Polish")` from `soe.i18n` in Python (language per request from the `X-SOE-Lang` header, English for MCP and tests), `T("English", "Polish")` in the page, `data-pl` attributes on static HTML. Never write a one-language string the player sees; `scripts/find_polish.py` lists Polish text outside pairs. Do not name a local variable `t` where `t()` is used.
- Real-character check: `scripts/run_corpus.py` on the saved data/corpus (never commit other players' characters). Run it after engine changes. `fetch_corpus.py` is off: poe.ninja's builds API is not for third parties.
- Prices: GGG's public Currency Exchange history (`soe/prices/ggg_exchange.py`, hourly digests gzipped in data/prices/cx for a week, names from RePoE base_items; an unfinished hour is never saved) is preferred for exchange items; poe.ninja for uniques. GGG app registration is closed now; the draft is docs/ggg-application.md (public client, PKCE, account:characters).
- Exchange data is full of odd trades (an item sold for a whole divine by mistake, stacks dumped for 1 exalted): never use an hour's lowest/highest ratio as a price or a margin. Prices are medians of hourly averages weighted by sqrt(items * paid), from the market that traded in the most hours; trends stay in one market. After any change there, look at the live result, not only at the tests.
- GGG's tool rules: one action per key press; clipboard/screen read once per key press; Client.txt only with the player's knowledge (switch in the Campaign tab); show the non-affiliation notice.
- poe.ninja: only the economy endpoints (poe.ninja/docs/api): `/poe2/api/economy/leagues`, `.../exchange/current/overview`, `.../stash/current/item/overview`. Named User-Agent, ETag, one request at a time, hourly at most, back off after 403/429 (soe/prices/ninja.py). Never characters, builds or `data/index-state`; tests/test_import.py checks the code for them.
- Auto-update: `soe/pipeline/autoupdate.py` checks at app start and on page visits (every 6 h): new PoB release (update + engine check + KB + poe2db, then the app swaps sessions), stale poe2db pages, prices, app commits behind origin (pulled only on the player's click; `scripts/start.bat` restarts on exit code 3). `SOE_AUTOUPDATE=0` turns it off. Force update (panel button "Force a full update", or `soe refresh --full`): rebuilds the KB, refetches all poe2db pages, crafting rules and prices, re-downloads a damaged PoB, pulls the app and restarts it.
- Web page: one syntax error blanks the whole app; `tests/test_page_js.py` runs `node --check` on its script
- Big patch / 1.0: `soe launch [--refresh]` (soe/pipeline/launch.py: every data source with a fingerprint, checks of what the code assumes, report in data/launch/; runbook docs/launch-1.0.md). A feature that depends on game data adds its source and a check there.
- Launch day: `soe update [tag]` (fetch → engine check on tests/builds → new KB → patch report in data/), `soe compare old new`
- MCP tools answer in English (MCP clients translate)
