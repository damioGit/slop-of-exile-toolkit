# Planning: the atlas, builds and .build files

## Atlas trees
The **Atlas** tab (In game) has the main tree, the Breach, Delirium, Ritual, Expedition, Abyss and Temple trees, and
the Genesis trees.

- Point at a node to see its effect and how many points it takes to reach it. Click to take the shortest way.
- Click a taken node to give it back. Red shows what goes with it.
- Search by name or effect, for example `rarity`. The panel next to the tree adds the effects up.
- Save the plan, or copy its code and send it to a friend.

The game's data does not say how many points you have, so the planner does not limit them. A few Genesis nodes have
no description.

## The game's Build Planner
Click **To the game (.build)** in the build panel. The file goes into the game's `BuildPlanner` folder and shows up
in game as hints: passives, gems with supports, and notes on items. The game only shows them and picks nothing for
you. A file that is already there is never replaced. Afterwards the toolkit lists what the file could not hold
(meta gems, for example). GGG calls this format experimental, so a patch can change it.

**Open a .build file…** does the opposite: it opens someone's file as a build. The file has no items, so the DPS and
the defences are without gear.

## A build from nothing
**Change build**, pick a class, an ascendancy and a level, then **New build**. It replaces the loaded build, so copy
that one's code first with **PoB code**. The **Classes** tab shows each ascendancy's passives.
