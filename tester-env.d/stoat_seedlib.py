#!/usr/bin/env python3
"""Shared helpers and fixed seed data for the Stoat tester-env seed/verify.

Deterministic seed state ("Harbor Watch" sailing community):
  * scripted HTTP API calls with fixed credentials - no browser automation,
    no direct DB writes, no random data
  * server-assigned ids, ULIDs, timestamps, discriminators and invite codes
    are looked up at run time and never asserted by value
  * a minimal RFC 6455 client reads the bonfire "Ready" event, mirroring how
    the web client bootstraps its server/channel/member list
"""
import base64
import json
import os
import socket
import urllib.error
import urllib.request

# ---------------------------------------------------------------- fixed data

ADMIN = "stoatadmin"

USERS = {
    # username: (email, password, display_name, profile content)
    ADMIN: ("stoat-admin@stoat.local", "StoatAdmin!2026",
            "Ruth Kessler", "Harbormaster of Stonefall Bay."),
    "sasha": ("sasha@stoat.local", "HarborSasha!2026",
              "Sasha Quinn", "Skips the sloop Kestrel."),
    "jules": ("jules@stoat.local", "HarborJules!2026",
              "Jules Ferro", "Crews on the yawl Starling."),
    "mateo": ("mateo@stoat.local", "HarborMateo!2026",
              "Mateo Lund", "Weekend sailor, owns Marlin."),
}

SERVER_NAME = "Harbor Watch"
SERVER_DESCRIPTION = "Marine weather and sailing community for Stonefall Bay."

# channel name -> (type, description)
CHANNELS = {
    "general": ("Text", "Everyday chat about Stonefall Bay"),
    "announcements": ("Text", "Official notices from the harbormaster"),
    "trip-reports": ("Text", "Write-ups from sails and cruises"),
    "gear-swap": ("Text", "Buy, sell, and trade sailing gear"),
    # "Voice" creates a voice-enabled text channel (Stoat merges voice into
    # text channels via the optional `voice` field in the v0 API)
    # "Voice" creates a voice-enabled text channel: Stoat merges voice into
    # text channels via the optional `voice` field of the v0 API
    "dock-talk": ("Voice", "Evening voice chat on the water"),
}

# role name -> (colour, hoist)
ROLES = {
    "Skipper": ("#1E88E5", True),
    "Crew": ("#7CB342", False),
}

# username -> role name
ROLE_MEMBERS = {
    ADMIN: "Skipper",
    "sasha": "Skipper",
    "jules": "Crew",
    "mateo": "Crew",
}

# channel name -> [(author username, content, pinned)]
MESSAGES = {
    "announcements": [
        (ADMIN, "Welcome to Harbor Watch! Weather briefings are posted here every Friday.", True),
        ("sasha", "Storm warning tonight: gusts to 40 knots, please stay docked after sunset.", False),
        (ADMIN, "Reminder: annual club dues are due at the end of the month.", False),
    ],
    "general": [
        ("mateo", "Morning all, light wind on the bay today.", False),
        ("jules", "Perfect for a shakedown sail on Starling.", False),
        ("sasha", "Kestrel heads out around noon if anyone wants to raft up.", False),
        (ADMIN, "Have fun out there and mind the tide tables.", False),
    ],
    "trip-reports": [
        ("jules", "Starling to Gull Rock and back, 12 nm, steady 15 knots out of the southwest.", False),
        ("mateo", "Overnight at Cedar Cove, anchored by the point. Calm night, great sunrise.", False),
        ("sasha", "Kestrel log: 18 nm around the lighthouse, two porpoise sightings.", False),
    ],
    "gear-swap": [
        ("sasha", "For sale: 40 m anchor rode, barely used, best offer.", False),
        ("mateo", "Looking for a second-hand spinnaker pole for Marlin.", False),
        ("jules", "Free to a good home: two old winch covers, pickup at the club.", False),
    ],
}

# direct message conversation: (user a, user b) -> [(author, content)]
DM = (ADMIN, "sasha")
DM_MESSAGES = [
    (ADMIN, "Sasha, can you draft the winter layup schedule for the marina?"),
    ("sasha", "On it, I will have a draft ready by Thursday."),
]

SERVER_MESSAGE_COUNT = sum(len(v) for v in MESSAGES.values())

# ------------------------------------------------------------------- helpers


def api(base, method, path, body=None, token=None):
    """Call the Revolt HTTP API; returns (status_code, parsed_body_or_text).

    Retries transparently on HTTP 429 (delta rate limits, retry_after in ms).
    """
    import time
    for attempt in range(8):
        status, parsed = _api_once(base, method, path, body, token)
        if status != 429 or attempt == 7:
            return status, parsed
        delay = parsed.get("retry_after", 10000) / 1000.0 + 0.3 \
            if isinstance(parsed, dict) else 10.3
        time.sleep(min(delay, 15))


def _api_once(base, method, path, body, token):
    req = urllib.request.Request(
        base.rstrip("/") + "/api" + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Content-Type": "application/json"})
    if token:
        req.add_header("x-session-token", token)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as err:
        raw = err.read()
        status = err.code
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw.decode(errors="replace")


def login(base, email, password, name="tester-env seed"):
    status, body = api(base, "POST", "/auth/session/login",
                      {"email": email, "password": password,
                       "friendly_name": name})
    if status != 200 or not isinstance(body, dict) or body.get("result") != "Success":
        return None
    return body["token"]


def logout(base, token):
    api(base, "POST", "/auth/session/logout", token=token)


def ws_ready(base, token, timeout=15):
    """Connect to the bonfire websocket and return the Ready event payload."""
    host = base.split("//", 1)[1]
    host, _, port = host.partition(":")
    port = int(port or "80")
    key = base64.b64encode(os.urandom(16)).decode()
    req = ("GET /ws?format=json&version=1&token=" + token + " HTTP/1.1\r\n"
           "Host: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
           "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
           % (host, port, key))
    sock = socket.create_connection((host, port), timeout=timeout)
    sock.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            raise RuntimeError("closed during websocket handshake")
        buf += chunk
    head, _, buf = buf.partition(b"\r\n\r\n")
    if b"101" not in head.split(b"\r\n")[0]:
        raise RuntimeError("websocket handshake failed: " + head.decode(errors="replace"))

    def fill(n):
        nonlocal buf
        while len(buf) < n:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("closed while reading websocket frame")
            buf += chunk

    while True:
        fill(2)
        opcode = buf[0] & 0x0F
        length = buf[1] & 0x7F
        idx = 2
        if length == 126:
            fill(4)
            length = int.from_bytes(buf[2:4], "big")
            idx = 4
        elif length == 127:
            fill(10)
            length = int.from_bytes(buf[2:10], "big")
            idx = 10
        fill(idx + length)
        payload = buf[idx:idx + length]
        buf = buf[idx + length:]
        if opcode == 8:  # close
            raise RuntimeError("websocket closed before Ready event")
        if opcode != 1:  # text frames only; ping/pong (9/10) carry no state
            continue
        event = json.loads(payload.decode())
        if event.get("type") == "Ready":
            sock.close()
            return event
