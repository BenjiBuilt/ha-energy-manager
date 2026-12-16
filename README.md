# Energy Manager for Home Assistant

A Home Assistant app that runs flexible loads (hot water, pool pump, EV charger and, later, a home battery) on spare solar and the cheapest grid energy, with a full energy dashboard in the sidebar.

Decisions are made by readable rules, not a black box. It starts in shadow mode so it can be compared with existing automations before it takes over.

## Install

1. In Home Assistant go to **Settings → Apps → App store**, open the ⋮ menu, choose **Repositories** and add `https://github.com/BenjiBuilt/ha-energy-manager`.
2. Find **Energy Manager** in the store, install it and start it.
3. Open **Energy Manager** from the sidebar.

See [the app's documentation](energy_manager/DOCS.md) for how it decides and how to go live.

## Development

```sh
pip install aiohttp pytest pytest-asyncio
pytest                                   # rules engine and tariff tests
python tools/fake_ha.py &                # a fake house on :8124
cd energy_manager && HA_URL=http://localhost:8124 HA_TOKEN=x DATA_DIR=/tmp/em python -m app.main
# UI on http://localhost:8099
```

Against a real Home Assistant, set `HA_URL` and a long-lived `HA_TOKEN` instead. The UI has no build step: plain HTML, CSS and JavaScript in `energy_manager/web`.
