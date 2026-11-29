# Registering the toolkit with GGG (OAuth)

Status 2026-11-29: GGG's developer docs say "We are currently unable to process new applications." Nothing can be
sent yet. This page is ready for when registration opens again (check https://www.pathofexile.com/developer/docs).
The application is made by the project owner, from their own Path of Exile account; nobody else can do it for them.

## What we would ask for

| Field | Value |
|---|---|
| Name | Slop of Exile Toolkit |
| Client type | **Public** (a desktop app cannot keep a client secret; GGG: executables that run independently from the game "must use a public OAuth client") |
| Grant | Authorization Code with PKCE (S256) |
| Redirect URI | `http://127.0.0.1:8770/oauth/callback` (public clients must use a local redirect) |
| Scopes | `account:profile`, `account:characters` (PoE2 characters: `GET /character/poe2`, `/character/poe2/<name>`), optionally `account:leagues`, `account:item_filter` |
| Not needed | any `service:*` scope (public clients cannot have them); Currency Exchange is already public |

What it would give the toolkit: importing the player's own characters again (the poe.ninja route is not allowed for
apps), resyncing after changes in game, and uploading the loot filter copy to the account (`account:item_filter`).

## Description to send

> Slop of Exile Toolkit is a free, open tool for Path of Exile 2 players that runs on their own computer. It
> imports the player's own characters into a Path of Building based optimizer to suggest passive, gem and gear
> changes, shows prices from the public Currency Exchange history, and manages the player's loot filter. It never
> reads game memory, injects anything or automates input: overlays follow GGG's rules (one action per key press,
> clipboard read once per key press, the Client.txt log only with the player's knowledge). No accounts, no
> payments, no ads. Tokens stay on the player's computer and are never shared.

## Rules the toolkit already follows (from the docs)

- User-Agent: `OAuth slop-of-exile-toolkit/<version> (contact: <owner's contact>)` once a client id exists.
- Read `X-Rate-Limit-*` headers and `Retry-After`; avoid 4xx responses.
- Public clients: refresh tokens last 7 days; store tokens only on the player's machine.
- Show "This product isn't affiliated with or endorsed by Grinding Gear Games in any way." (main window, README).
- No reverse-engineered endpoints.

## Price data meanwhile

- Currency, omens, runes, soul cores, essences and other exchange items: GGG's public Currency Exchange history
  (`soe/prices/ggg_exchange.py`), no registration needed.
- Uniques: poe.ninja's economy endpoints when they answer (they are behind a bot check for apps at the moment);
  otherwise the last saved copy.
