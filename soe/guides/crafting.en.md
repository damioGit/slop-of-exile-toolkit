# Crafting basics (PoE2)

The rules the Forge and the Simulator use (checked on poe2db, 2026-11):

| Currency | What it does |
|---|---|
| Orb of Transmutation | normal → magic with 1 mod |
| Orb of Augmentation | adds a mod to a magic item (magic: 1 prefix + 1 suffix at most) |
| Regal Orb | magic → rare, adds 1 mod |
| Orb of Alchemy | normal → rare with 4 random mods |
| Exalted Orb | adds 1 random mod to a rare (3 prefixes + 3 suffixes at most; a few bases, like the Dusk Amulet, have other limits) |
| Greater / Perfect Exalted Orb | the same, only mods of level 35+ / 50+ |
| Chaos Orb | removes a random mod and adds a random one |
| Orb of Annulment | removes a random mod |
| Lesser / normal / Greater Essence | magic → rare with the essence's mod |
| Perfect Essence | on a rare: removes a random mod and adds its mod |

Omens steer them: **Sinistral / Dextral Exaltation** (the exalt adds a prefix / suffix), **Annulment** (removes a
prefix / suffix), **Crystallisation** (the Perfect Essence removes a prefix / suffix), **Light** (annul removes the
desecrated mod).

## How to use the toolkit for it

1. **Forge**: pick the base, item level and the mods you want (with a minimum tier). It compares routes by chance
   per try and expected cost, on poe2db's spawn weights and poe.ninja prices.
2. "Try it in the simulator": apply the currency yourself. "What next" shows, for every currency, how often one
   step adds a wanted mod or takes one away, and its price.
3. Mods of one family never sit on one item together; a mod nobody wants still takes a slot. That is why "fill the
   side you do not need first" (so exalts land where you want) often beats raw luck.
