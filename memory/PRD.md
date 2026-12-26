# OAO Control Center Discord Bot — PRD

## Original Problem
Refactor an existing single-file `bot.py` (2716 lines) Discord bot into a
clean cog-based project, apply 8 specific bug fixes, and produce a
ready-to-deploy repo for Railway. Follow-on requests added persistent
views, per-server alert channels, tests+CI, `/oao_stats` daily snapshot,
and a new Ratholes management feature (lat/lon + image upload).

## User Personas
- **Bot operator** (repo owner) — deploys to Railway, configures env vars.
- **Discord users** — interact via `/oao_dashboard` and buttons/modals.

## Core Requirements (static)
- discord.py + aiohttp + python-dotenv, Python 3.11+
- Cog-based structure with clear separation of domain concerns
- Env-var-driven secrets (`TOKEN`, `API_KEY`)
- Retry-with-backoff API client
- Thread/async-safe cross-cog state manager
- Railway-ready (`Procfile`, `.env.example`, README with deploy steps)

## Delivered
### 2026-01 — Refactor + 8 bug fixes
- `bot.py`, `config.py`, `api_client.py`, `state.py`, `utils.py`
- `cogs/`: generators, dinos, spam_zones, dashboard, alerts, logging_cog
- All 8 original bug fixes applied and verified via sanity tests.

### 2026-02 — Feature adds
- **Persistent views** across bot restarts.
- **Per-server / per-severity alert channels**.
- **`/oao_stats`** daily snapshot command.
- **`tests/`** pytest suite.
- **Ratholes CRUD** feature (`cogs/ratholes.py`) — Modals-based, with
  Latitude/Longitude fields.
- **Rathole image upload flow** — 2-step prompt-then-drop pattern; bot
  POSTs image to PHP `upload_rathole_image.php` and stores permanent URL.
- **Timezone fix (2026-02)** — Generator `updated_at` now writes naive UTC
  ISO strings (no `+00:00`) so MySQL strict mode accepts them, restoring
  correct countdown math. Confirmed working by user.
- **Rathole embed always shows Coordinates (2026-02)** — regression fix
  after user reported missing lat/lon on the browse card. The
  `_rathole_embed` function now always renders a `Coordinates` field
  (using `—` when unset), and `"0"` is treated as a valid coordinate.
  Verified by 7 new pytest regression tests in `tests/test_ratholes.py`.

### 2026-06 — Zones feature
- New `cogs/zones.py`: per-server zone list, Add / Edit (rename) / Delete via
  Server menu -> **Zones** (anyone can manage).
- Zone dropdown (Label+Select inside modals, discord.py>=2.6) replaces free-text
  zone fields in Generators (subzone, server picked first if unknown), Dino Feed,
  Spam Zones, Ratholes, TP Check. Forms blocked with "add a zone first" if none.
- 10-min zone cache (empty results never cached), warmed on server menu open;
  modal-gating fetch capped at 2.5s to respect Discord's 3s limit.
- PHP_SETUP.md: `zones` table, ALTERs adding `zone` to ratholes/tp_check/dino_feed,
  zones/add/update(cascading rename)/delete PHP, updated rathole/TP PHP.
- 120 pytest tests pass (tests/test_zones.py, tests/test_zones_review.py).

### 2026-11 — Alerts fix
- Root cause: ALERT/LOG/STATS channel + role ids were hard-coded 0 in config.py
  (Railway Variables ignored) so alerts were silently skipped.
- Now read from Railway Variables: ALERT_CHANNEL_ID, LOG_CHANNEL_ID, STATS_CHANNEL_ID,
  GEN_CHANNEL_ID, DEFAULT_ROLE, SERVER_ROLES ("2491:id,2175:id"); mentions auto-stripped.
- Startup log reports each channel OK/NOT FOUND; missing alert channel logs a WARNING.
- "RAN OUT" label when a generator hits 0.

### 2026-11 — "Didn't respond in time" fix
- Generators tab buttons (Dashboard/Search/Tools) re-fetched all generators before
  answering Discord (>3s on slow PHP). Now defer first, reuse loaded data, keep
  server/subzone filters. Same defer-first fix on search-result jump, Delete buttons
  (dino/spam/rathole), rathole Upload Image.

### 2026-11 — Search tab root cause + 4 features
- Search tab failure root cause: subzone filter listed every subzone (>25) and duplicate
  generator names -> Discord rejected the menu. All generator selects now unique/<=25.
- Test Alert button (Generators -> Tools), alert thresholds 24h/12h/2h (env overridable),
  hourly CRITICAL/RAN OUT reminder pings (ALERT_REMINDER_MINUTES), /oao_find global search
  (cogs/find.py). 153 tests pass.

### 2026-12 — Alert batching + time-left on select
- Selecting a generator now shows "Name - Xd Yh left (Server - subzone)".
- Alerts/reminders/resolves combined into ONE message per server per check
  (grouped RAN OUT / CRITICAL / VERY LOW / LOW), split under 2000 chars.
- Investigated "all ran out": PHP rows show days=179, updated_at=2026-06-21 -> per bot
  maths they hit 0 around 2026-12-17. Awaiting user confirmation of in-game fuel.
- Deploy flow: Save to GitHub -> main; Railway Root Directory must be /discord-bot.

### 2026-12 — Global find picker + reports
- /oao_find and a new persistent **Find** button on the home screen: results dropdown
  "[Gen]/[TP]/[Rathole]/[Spam]/[Dino Feed] name - Server X · zone"; selecting opens that
  item's normal screen (generator actions, TP view at item, rathole view, dino/spam views).
- cogs/reports.py: /oao_stale + Tools "Stale 30d+" button, /oao_planner (next 7 days,
  sorted, Discord timestamps), /oao_leaderboard (parses bot's UPDATE lines in LOG channel,
  last 7 days), weekly post (planner + leaderboard) WEEKLY_POST_WEEKDAY/HOUR_UTC to
  WEEKLY_CHANNEL_ID (fallback STATS->ALERT->LOG). Embeds kept under Discord size limits.
- 199 tests pass (iteration_18).

### 2026-12 — Planner refuel dropdown + leaderboard shoutout
- Planner posts (/oao_planner + weekly) carry a persistent dropdown (custom_id
  oao:planner:pick, re-registered on startup) -> pick generator -> Refuel/Subzone/... actions.
- Log lines now end with "(id:<user id>)"; weekly post adds a congratulations message
  tagging top refueller(s) (ties supported; older lines without id show bold name).

- 2026-12: Persistent "Planner" button (oao:nav:planner) on the home dashboard, private result + refuel dropdown.

- 2026-12: Per-server Planner button in each server menu (oao:menu:planner:{server}); Leaderboard button (oao:nav:leaderboard) on home.

- 2026-12: Server Status + generator dashboard footer now count down from last refuel (same maths as alerts); PHP summary only a fallback. Shows "Ran out" count.

- 2026-12: Per-server Leaderboard button in each server menu (oao:menu:leaderboard:{server}), filters log lines by [server].

- 2026-12: /oao_stats stuck "thinking" fix: 13 backend calls were sequential (up to ~48s each with retries). Now parallel with 40s overall cap, partial-snapshot banner, Ran out count.

## Prioritised Backlog
### P1
- `/oao_version` command (bot version + loaded cogs)

### P2 / Future (no active requests)
- Per-user permission gates via Discord role checks in modals
- Optional: additional Rathole fields (tags, visibility, notes)
- Optional: CI workflow to run pytest on push

## Files of interest
- `discord-bot/config.py` — constants & endpoints (incl. `API_UPLOAD_RATHOLE_IMAGE`, `API_RATHOLES`)
- `discord-bot/api_client.py` — retries + timeouts
- `discord-bot/state.py` — StateManager
- `discord-bot/utils.py` — effective_days, format_time
- `discord-bot/cogs/generators.py` — refuel modals + naive-UTC datetime write
- `discord-bot/cogs/alerts.py` — alert state machine
- `discord-bot/cogs/ratholes.py` — Rathole CRUD, modals, image upload
- `discord-bot/PHP_SETUP.md` — SQL schemas + PHP endpoints for user's backend

## Critical Ops Notes
- **MySQL strict mode**: never send timezone-aware ISO timestamps to the PHP
  backend. Use naive UTC (`datetime.utcnow().isoformat()` style).
- **Discord Modals cannot accept file uploads** — Ratholes uses a
  prompt+drop pattern with a 90s wait.
- **Railway env vars** must be explicitly *shared* to the bot service.
- **DB is external** (user's PHP/MySQL). Schema changes go through
  `PHP_SETUP.md` for the user to apply manually.
