# ArknightsPlanner

A Windows desktop planner for Arknights operator development. It estimates upgrade materials for one or more owned operators, accounts for inventory imported from MAA, and summarizes remaining material shortages.

> This is an unofficial, read-only community tool. It is not affiliated with Hypergryph, Arknights, or MAA. Game data and third-party interfaces can change; verify plans in game.

## Features

- Read operator progress from a local account snapshot or sync through the official Skland login page in the desktop app.
- Import MAA inventory exports in ArkPlanner/Lolicon JSON, Markdown, or CSV formats.
- Plan elite promotion, level, skill level, and mastery for multiple operators.
- Aggregate material requirements, consume owned inventory, recursively expand eligible workshop recipes, and account for LMD costs.
- Persist plans and inventory locally.

## Requirements

- Windows 10/11
- Python 3.10+
- WebView2 Runtime
- Game data files (see below)

## Setup

From the repository root, install dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Place compatible Arknights static game data files under `work/`:

- `character_table.json`
- `item_table.json`
- `gamedata_const.json`
- `synthesis_recipes.json`
- `skill_table.json` (optional)

These data files are intentionally not included in this source repository. See [DATA_SOURCES.md](DATA_SOURCES.md) for provenance and limitations. Launch the app with:

```powershell
python .\src\planner_gui.py
```

## Privacy

The application handles account progress, operator data, and inventory. It stores its working data under `%LOCALAPPDATA%\ArknightsPlanner`; do not publish account snapshots, authentication cookies, credentials, or inventory exports. The Skland integration uses the app's embedded official login page and only reads bound roles/player info. The standalone legacy `src/read_account.py` CLI requires a user-supplied session token and is retained for development; do not share that token.

## Calculation limits

The planner currently does not account for modules, trust, potential, stage farming counts, or event currency conversion. Random workshop byproducts are excluded; same-rarity chip conversion is treated as a direct requirement to avoid conversion cycles. The game data snapshot and upstream community interfaces are not official stable APIs.

## License

The original source code in this repository is provided under the MIT License. Game assets, game data, names, and third-party components remain subject to their respective owners' terms. See [LICENSE](LICENSE).
