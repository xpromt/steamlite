# SteamLite

Ultra-lightweight Steam client for Windows — your library, store categories and
game launching without running the full Steam client at boot.

Steam itself only starts on demand, when you click **Play** or **Install**.

## Features

- **My Library** — all owned games with playtime stats, sort, search, "installed only" filter
- **Installed detection** — reads local `appmanifest_*.acf` files across all Steam library folders
- **Favorites** — star games to pin them on top (stored locally, no Steam needed)
- **New Games** — store featured categories with genres, prices and discounts (region-aware)
- **Play / Install buttons** — fire `steam://run` / `steam://install` host-side (no browser prompts)
- **No CORS proxy needed** — the local server proxies Steam API calls itself
- **API key stays local** — in `config.json`, never sent to third-party proxies

## Requirements

- Windows 10/11 with Steam installed
- Python 3.x (stdlib only — no pip installs)
- Microsoft Edge (for the chromeless app window)
- A [Steam Web API key](https://steamcommunity.com/dev/apikey) and your SteamID64
  (profile → account details; game details must be set to Public)

## Setup

```bat
copy config.example.json config.json
:: edit config.json — paste your API key + SteamID64 + store region (e.g. "us", "ua")
```

## Run

```bat
wscript.exe launch.vbs
```

`launch.vbs` starts `steamlite_server.py` hidden via `pythonw.exe` (edit the
python path inside if yours differs) and opens `http://127.0.0.1:8377/` as an
Edge app window. Server binds to localhost only.

## Autostart on boot

```bat
reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v SteamLite /t REG_SZ /d "wscript.exe \"<path>\launch.vbs\"" /f
```

Tip: disable *"Run Steam when my computer starts"* in Steam → Settings →
Interface so native Steam doesn't re-add itself.

## Files

| File | Purpose |
|---|---|
| `steamlite_server.py` | Local server: UI host, API proxy, game launcher, image resolver |
| `index.html` | Single-page UI (Tailwind CDN, no build step) |
| `launch.vbs` | Boot/launcher script (server + app window) |
| `config.json` | **git-ignored** — your API key, SteamID64, region |
| `favorites.json` | **git-ignored** — starred games |

Not affiliated with Valve Corporation.
