# OnQue: SlideQueue module for Bitfocus Companion

> **Looking for the module to install?** It is in [`../companion`](../companion). This folder holds the
> earlier 1.0.1 source (module id `slidequeue`, for Companion 4.2). The current module, 2.1.0, has its source at
> [OnQue-Tools/companion-module-onque-slidequeue](https://github.com/OnQue-Tools/companion-module-onque-slidequeue).

Stream Deck control of SlideQueue: slide count, next/previous slide, next deck, one arm button per
deck (named, red while live, amber while loading), disarm. It talks to SlideQueue's web remote
(HTTP + live updates), so SlideQueue needs **Enable web remote** ticked in its settings.

How to use it in Companion: [companion/HELP.md](companion/HELP.md) (also shown in Companion's help for
the connection).

## Install

1. In Companion, open **Modules** and click **Import module package**, then pick `slidequeue-1.0.1.tgz`.
2. Under **Connections**, add **OnQue: SlideQueue**. Enter the address (`127.0.0.1` on the same PC), the port
   (`8760`) and the Shared token if SlideQueue has one.
3. Drag buttons from **Presets** (listed under the connection's label, `slidequeue` by default) onto the
   Stream Deck.

## Build

```
npm install
npm run package     # tsc + companion-module-build -> slidequeue-<version>.tgz
```

`npm run package` checks the package really contains `pkg/main.js`. On this PC PowerShell scripts are
disabled, which makes the stock build tool write a `.tgz` without the code; the script allows scripts
for the build process only.

Companion 4.2.5 accepts module API 1.14 at most, so `@companion-module/base` is pinned to 1.14.1 (with
`@companion-module/tools` 2.9.1). Move to base 2.x only once Companion is upgraded.

## Test

```
npm test            # all tests; the package test uses pkg/ from the last `npm run package`
npm run typecheck
```

- `test/state.test.ts`, `test/sse.test.ts`, `test/definitions.test.ts`: button logic, no network.
- `test/client.test.ts`: the connection against SlideQueue's real `legacy/remote_server.py`, run with a
  fake core (`test/fake_slidequeue.py`) on a random port. Uses `../.venv/Scripts/python.exe`
  (override with `SLIDEQUEUE_PYTHON`).
- `test/package.test.ts`: the built `pkg/main.js`, driven the way Companion drives it (IPC), against the
  fake SlideQueue. It refuses to press anything unless the module is talking to the fake.

None of the tests open PowerPoint or a window, or talk to a running SlideQueue or Companion.
