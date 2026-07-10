"""OAO A2S Relay — Steam A2S over HTTP for the OAO Discord bot.

Runs on any Linux machine that can send UDP to arbitrary ports. Exposes
a single authenticated endpoint that queries an ARK server via A2S and
returns JSON.

Auth: every request must carry `X-API-Key: <RELAY_API_KEY>` matching the
env var of the same name.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple

import a2s
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("relay")

RELAY_API_KEY = os.getenv("RELAY_API_KEY", "").strip()
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "120"))
A2S_TIMEOUT_S = float(os.getenv("A2S_TIMEOUT_S", "3.0"))

app = FastAPI(title="OAO A2S Relay", version="1.0")

# in-memory per-IP rate-limit window
_hits: Dict[str, Deque[float]] = defaultdict(deque)


def _require_key(x_api_key: str = Header(default="")) -> None:
    if not RELAY_API_KEY:
        log.warning("RELAY_API_KEY is not set — refusing all requests.")
        raise HTTPException(status_code=500, detail="Relay not configured")
    if x_api_key != RELAY_API_KEY:
        raise HTTPException(status_code=401, detail="Bad or missing X-API-Key")


def _rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    window = _hits[ip]
    while window and now - window[0] > 60:
        window.popleft()
    if len(window) >= RATE_LIMIT_PER_MIN:
        raise HTTPException(status_code=429, detail="Rate limit exceeded")
    window.append(now)


@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/query", dependencies=[Depends(_require_key), Depends(_rate_limit)])
async def query(
    ip: str = Query(..., min_length=3),
    port: int = Query(..., ge=1, le=65535),
) -> JSONResponse:
    address: Tuple[str, int] = (ip, port)
    try:
        # a2s.info() and a2s.players() are synchronous — run in a thread so
        # multiple requests can be in flight concurrently.
        info, players = await asyncio.gather(
            asyncio.to_thread(a2s.info, address, timeout=A2S_TIMEOUT_S),
            asyncio.to_thread(a2s.players, address, timeout=A2S_TIMEOUT_S),
        )
    except Exception as e:  # noqa: BLE001
        log.warning("A2S query failed for %s:%s → %s", ip, port, e)
        return JSONResponse(
            status_code=502,
            content={
                "status": "error",
                "error": str(e),
                "server_name": None,
                "player_count": 0,
                "max_players": 0,
                "players": [],
            },
        )

    roster = []
    for p in players:
        name = (p.name or "").strip()
        if not name:
            continue  # A2S sometimes returns empty slots
        roster.append(
            {
                "name": name,
                "duration_seconds": int(p.duration),
                "score": int(p.score),
            }
        )

    return JSONResponse(
        content={
            "status": "ok",
            "server_name": info.server_name,
            "map": info.map_name,
            "player_count": info.player_count,
            "max_players": info.max_players,
            "players": roster,
        }
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "relay:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8765")),
        log_level=os.getenv("LOG_LEVEL", "info").lower(),
    )
