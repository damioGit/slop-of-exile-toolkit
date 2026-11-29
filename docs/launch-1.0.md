# Launch day (1.0 or any big patch)

Everything the toolkit knows about the game comes from outside sources. On a big patch they change on different
days, so the order matters. `soe launch` (or the Hub: Data panel → "Big patch check") lists every source, checks what
the code assumes about the game and writes a report to `data/launch/report-<time>.md`, with the changes since the
last check.

## Before the patch

1. `soe launch` on the old patch: the snapshot it saves is what launch day is compared with.
2. Save real item texts (Ctrl+C in game) of each item class into `tests/items/` when 1.0 is out: rings, weapons,
   waystones, tablets, gems, currency. The parser is tested on what the game really copies.

## When the patch is live

| When | What changes | What to run | What the toolkit does |
|---|---|---|---|
| Patch day | new league name | nothing | poe.ninja league is found again within a day; `soe launch --refresh` finds it now |
| Patch day | trade stat wording | `soe launch --refresh` | trade stats cache is dropped and fetched again |
| Hours later | poe2db pages (mods, weights, essences, waystones, tablets, emotions) | `soe launch --refresh` | every poe2db page and regex mod list is fetched again |
| Days later | Path of Building release (tree, uniques, gems, bases, mods) | `soe update` (or `--refresh`) | engine check on tests/builds, new knowledge base, patch report `data/patch-<old>-<new>.md` |
| After PoB | instilling recipes | nothing | recipes come from PoB's tree data of the new version |
| After PoB | crafting orbs, omens, bones | Data panel: review the rules | the crafting rules sensor shows what reads differently |

Then `soe launch` again and work through the report: errors first.

## What the checks cover (soe/pipeline/launch.py)

- **instill**: recipes exist in the tree data; every emotion has an item name; emotions have prices.
- **regex**: every context has mod lines; every ready-made entry still matches a mod.
- **trade / price check**: every base type has a trade category and a slot in the price overlay.
- **stat weights**: PoB still understands every stat line; the trade site still knows them (Quick Upgrade).
- **campaign**: zones in your Client.txt that the route does not know (new acts and zones).
- **crafting**: orbs, omens and bones that read differently on poe2db.
- **poe.ninja**: categories that fail (renamed, removed, or a bot check), a league with too few prices.

## Things that need a person

- Campaign route and zones for new acts (`soe/game/data`): the route is MultiTool's (MIT); write the new acts in the
  same format, keep NOTICE.md.
- New item classes in the price overlay (`soe/items/parse.py` CLASS_SLOTS) and trade categories
  (`soe/prices/trade.py` CATEGORY).
- New currencies in the craft simulator (`soe/items/simulator.py` actions) and Forge routes (`soe/items/crafter.py`).
- Loot filter keywords: run the filter tester on the new filters people publish; unknown conditions are listed as
  "not checked".

Adding a feature that depends on game data: add its source and a check to `soe/pipeline/launch.py`.
