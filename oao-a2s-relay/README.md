# OAO A2S Relay

Tiny HTTP → Steam A2S bridge. Runs on any Linux box, VPS or Raspberry
Pi that can reach ARK: Survival Ascended servers on their UDP query
port. The OAO Discord bot calls this relay to fetch the *live* player
list (BattleMetrics doesn't expose it without ownership).

## Why we need it
BattleMetrics API only returns the player *count*, not names. The BM
website is behind Cloudflare's JS challenge. Direct Steam A2S UDP
queries return the full roster instantly — but Railway (where the bot
runs) can't send arbitrary outbound UDP. So we split it: the bot on
Railway calls this relay over HTTPS/HTTP, and the relay speaks A2S to
each ARK server.

## Requirements
- Any Linux machine with:
  - Python 3.11+
  - Outbound UDP allowed to arbitrary ports (most home routers / VPS)
  - An always-on network connection
- OR just Docker.

## Quickstart (Docker — recommended)

```bash
cd oao-a2s-relay
cp .env.example .env
# edit .env, set RELAY_API_KEY to a long random string
docker compose up -d
```

The relay listens on port `8765` by default. Test it:

```bash
curl "http://<host>:8765/query?ip=5.62.112.81&port=7785" \
     -H "X-API-Key: <the key you set>"
```

Response:
```json
{
  "server_name": "EU-PVP-Aberration2491",
  "player_count": 1,
  "max_players": 70,
  "map": "Aberration_WP",
  "players": [
    {"name": "SurvivorBob", "duration_seconds": 2340, "score": 0}
  ]
}
```

## Quickstart (plain Python — no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export RELAY_API_KEY="pick-something-long-and-random"
python relay.py
```

## Exposing to the internet (so the Railway bot can reach it)

If the box is behind NAT, use one of:
- **Cloudflare Tunnel** (free): `cloudflared tunnel --url http://localhost:8765`
- **ngrok** (free tier): `ngrok http 8765`
- **Tailscale Funnel**: `tailscale funnel 8765`
- Port-forward `8765` on your router and use your public IP / DDNS
  hostname.

Whatever URL you get, put it in the Railway bot's env vars:
```
RELAY_URL = https://your-tunnel-or-ip:port
RELAY_API_KEY = <same key you set on the relay>
```

## Security
- **Always** set `RELAY_API_KEY`. Requests without the correct
  `X-API-Key` header get 401. Otherwise anyone on the internet can
  proxy UDP through your box.
- The relay only speaks A2S (`A2S_INFO`, `A2S_PLAYER`) — no arbitrary
  UDP forwarding.
- Requests are rate-limited to a modest per-IP quota.

## Health check
```
GET /health   →  200 {"status":"ok"}
```
