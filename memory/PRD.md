# OAO Control Center Discord Bot — PRD

## Original Problem
Refactor an existing single-file `bot.py` (2716 lines) Discord bot into a
clean cog-based project, apply 8 specific bug fixes, and produce a
ready-to-deploy repo for Railway.

## User Personas
- **Bot operator** (repo owner) — deploys to Railway, configures env vars.
- **Discord users** — interact via `/oao_dashboard` and buttons/modals.

## Core Requirements (static)
- discord.py + aiohttp + python-dotenv, Python 3.11+
- Keep all existing features and command names/UX
- Cog-based structure with clear separation of domain concerns
- Env-var-driven secrets (`TOKEN`, `API_KEY`)
- Retry-with-backoff API client
- Thread/async-safe cross-cog state manager
- Railway-ready (`Procfile`, `.env.example`, README with deploy steps)

## Delivered — 2026-01
### Structure
- `bot.py`, `config.py`, `api_client.py`, `state.py`, `utils.py`
- `cogs/`: generators, dinos, spam_zones, dashboard, alerts, logging_cog
- `requirements.txt`, `Procfile`, `.env.example`, `.gitignore`, `README.md`

### Bug fixes (all 8)
1. `refresh_dashboard()` — real implementation, edits stored messages.
2. `DEFAULT_ROLE` — defined in `config.py`, safe fallback in alerts.
3. `API_SPAM_MAP` duplicate definition removed.
4. `last_deleted`/`last_alerts`/`last_refuel_user`/dashboard registry moved
   into `StateManager` with `asyncio.Lock`.
5. Alert resolution only fires when state returns to `HEALTHY`; escalations
   edit the existing alert message in place.
6. `updated_at` day math is timezone-aware (`datetime.now(timezone.utc)`)
   with clamp-to-zero (`utils.effective_days`).
7. `API_KEY` read from `os.getenv("API_KEY")`; startup fails fast if missing.
8. API calls retry 3× with exponential backoff (1s / 2s / 4s) via
   `ApiClient._request`.

### Verified via sanity tests (no Discord runtime available here)
- Lint clean, all cogs import
- effective_days handles naive/aware timestamps + clamp
- classify() correctly maps hours -> AlertState
- Retry loop performs exactly N attempts then returns []
- API_SPAM_MAP defined exactly once
- API_KEY reads from env

## Prioritised Backlog
### P1 (post-deploy)
- Fill actual channel/role IDs in `config.py`
- Point Railway env vars `TOKEN` and `API_KEY`
- Live-fire smoke test in the Discord server

### P2 / Future
- Per-user permission gates via Discord role checks in modals
- Multiple alert channels (per server or per severity)
- Persistent view registration on startup for durable UI after restarts
- Unit tests directory (`tests/`) + CI

## Files of interest
- `discord-bot/config.py` — all constants & endpoints
- `discord-bot/api_client.py` — retries + timeouts
- `discord-bot/state.py` — StateManager
- `discord-bot/utils.py` — effective_days, format_time
- `discord-bot/cogs/alerts.py` — bug fix #5 state-machine
- `discord-bot/cogs/generators.py::refresh_dashboard` — bug fix #1
