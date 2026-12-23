# Kraft panel for the Herdr desktop app

Lists your live [Kraft](https://kraft-sdlc.dev/) work items in [Herdr](https://herdr.dev/)'s desktop app, the ones that need you first, and lets you answer them there.

![The Kraft panel in Herdr](preview.png)

_Added in next_

For Herdr in a terminal, use [the plugin](../herdr/README.md) instead. Neither works in the other program.

## Install

macOS, checked against Herdr 0.1.21. Herdr has no install command for mods, so clone the built-in layout, then copy the folder from a checkout of this repository:

```bash
herdr-app do layout.clone '{"name":"main","as":"my-layout"}'
```

```bash
cp -R plugins/herdr-app/mods/kraft ~/.config/herdr-app/mods/
```

Herdr loads it within a second. Copy it again to update, and delete the folder to remove it. The mod runs `kraft` (through `env` when your shell sets which Kraft is yours), `osascript`, `open`, `test` and your login shell, to start Kraft and to read which Kraft is yours. It shows only a Kraft on this Mac. It reaches no network and reads no files itself.

The [guide](https://kraft-sdlc.dev/next/guides/day-to-day/herdr-app) covers the buttons, the notifications and when Approve sends you to the web UI or the console.

## Change it

- `mods/kraft/board.js` holds the rules as plain functions. `just test-herdr-app` runs their tests.
- `mods/kraft/main.js` draws and acts. Check that Herdr loads it with `herdr-app check plugins/herdr-app/mods/kraft`; CI has no Herdr.
- `contract.json` names the statuses and fields the mod reads. `tests/api/test_herdr_app_contract.py` fails when Kraft stops sending one.
- `RECIPE.md` is Herdr's convention: the brief an agent builds the mod from.
