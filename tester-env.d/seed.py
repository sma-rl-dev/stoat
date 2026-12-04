#!/usr/bin/env python3
"""Deterministic seed provisioning for the Stoat tester-env stack.

Creates the "Harbor Watch" community through the Revolt HTTP API with fixed
credentials. Re-running repairs: it re-pins display names, channel names and
descriptions, role colours, role membership, the invite set, friendships,
DM history and every channel message to the exact expected state, deleting
anything unexpected. Server-assigned ids/codes are resolved at run time.
"""
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import stoat_seedlib as lib

ADMIN = lib.ADMIN


def die(msg):
    print("SEED FAIL: " + msg)
    sys.exit(1)


def main(base):
    tokens, ids = {}, {}

    # -- 1. fixed users (register if missing, then re-pin profile fields) ----
    print("==> Ensuring %d fixed users" % len(lib.USERS))
    for username, (email, password, display, profile) in lib.USERS.items():
        token = lib.login(base, email, password)
        if token is None:
            status, _ = lib.api(base, "POST", "/auth/account/create",
                                {"email": email, "password": password})
            if status not in (200, 204):
                die("account/create %s returned HTTP %s" % (email, status))
            token = lib.login(base, email, password)
            if token is None:
                die("login failed for %s after registration" % email)
            status, body = lib.api(base, "POST", "/onboard/complete",
                                   {"username": username}, token=token)
            if status != 200:
                die("onboard/complete %s returned HTTP %s %r" % (username, status, body))
        tokens[username] = token
        status, me = lib.api(base, "GET", "/users/@me", token=token)
        if status != 200:
            die("fetch @me for %s returned HTTP %s" % (username, status))
        ids[username] = me["_id"]
        lib.api(base, "PATCH", "/users/" + me["_id"],
                {"display_name": display, "profile": {"content": profile}},
                token=token)
        print("    user %-9s (%s)" % (username, display))

    # -- 2. server -----------------------------------------------------------
    ready = lib.ws_ready(base, tokens[ADMIN])
    server = next((s for s in ready.get("servers", [])
                   if s.get("name") == lib.SERVER_NAME), None)
    if server is None:
        status, body = lib.api(base, "POST", "/servers/create",
                               {"name": lib.SERVER_NAME,
                                "description": lib.SERVER_DESCRIPTION},
                               token=tokens[ADMIN])
        if status != 200:
            die("server create returned HTTP %s %r" % (status, body))
        server = body["server"]
        print("==> Created server %s" % lib.SERVER_NAME)
    else:
        lib.api(base, "PATCH", "/servers/" + server["_id"],
                {"name": lib.SERVER_NAME,
                 "description": lib.SERVER_DESCRIPTION},
                token=tokens[ADMIN])
        print("==> Server %s already present (re-pinned)" % lib.SERVER_NAME)
    sid = server["_id"]

    # -- 3. channels ---------------------------------------------------------
    status, body = lib.api(base, "GET", "/servers/%s?include_channels=true" % sid,
                           token=tokens[ADMIN])
    channels = {c["name"]: c["_id"] for c in body.get("channels", [])}
    if "General" in channels and "general" not in channels:
        lib.api(base, "PATCH", "/channels/" + channels.pop("General"),
                {"name": "general",
                 "description": lib.CHANNELS["general"][1]},
                token=tokens[ADMIN])
        channels["general"] = None  # resolved below
    status, body = lib.api(base, "GET", "/servers/%s?include_channels=true" % sid,
                           token=tokens[ADMIN])
    channels = {c["name"]: c["_id"] for c in body.get("channels", [])}
    chan_types = {c["name"]: c.get("channel_type") for c in body.get("channels", [])}
    for name, (ctype, desc) in lib.CHANNELS.items():
        if name not in channels:
            status, body = lib.api(base, "POST", "/servers/%s/channels" % sid,
                                   {"type": ctype, "name": name,
                                    "description": desc},
                                   token=tokens[ADMIN])
            if status != 200:
                die("channel create %s returned HTTP %s %r" % (name, status, body))
            channels[name] = body["_id"]
            print("    + channel %-13s (%s)" % (name, ctype))
        else:
            lib.api(base, "PATCH", "/channels/" + channels[name],
                    {"name": name, "description": desc}, token=tokens[ADMIN])
    print("==> %d channels present (%s)" % (
        len(channels), ", ".join(sorted(lib.CHANNELS))))

    # -- 4. roles ------------------------------------------------------------
    status, body = lib.api(base, "GET", "/servers/" + sid, token=tokens[ADMIN])
    roles = {r["name"]: rid for rid, r in body.get("roles", {}).items()}
    for name, (colour, hoist) in lib.ROLES.items():
        if name not in roles:
            status, body = lib.api(base, "POST", "/servers/%s/roles" % sid,
                                   {"name": name}, token=tokens[ADMIN])
            if status != 200:
                die("role create %s returned HTTP %s" % (name, status))
            roles[name] = body["id"] if isinstance(body, dict) and "id" in body else body["role"]["id"]
            print("    + role %s" % name)
        lib.api(base, "PATCH", "/servers/%s/roles/%s" % (sid, roles[name]),
                {"name": name, "colour": colour, "hoist": hoist},
                token=tokens[ADMIN])

    # -- 5. members via invite, then exact role assignment --------------------
    def members():
        _, body = lib.api(base, "GET", "/servers/%s/members" % sid,
                          token=tokens[ADMIN])
        return body["members"]

    have = {m["_id"]["user"] for m in members()}
    missing = [u for u in lib.USERS if ids[u] not in have]
    if missing:
        _, invites = lib.api(base, "GET", "/servers/%s/invites" % sid,
                             token=tokens[ADMIN])
        codes = invites if isinstance(invites, list) else []
        if not codes:
            status, body = lib.api(base, "POST", "/channels/%s/invites" % channels["general"],
                                   {}, token=tokens[ADMIN])
            if status != 200:
                die("invite create returned HTTP %s %r" % (status, body))
            codes = [body["_id"] if isinstance(body, dict) else body]
        for username in missing:
            status, body = lib.api(base, "POST", "/invites/" + codes[0],
                                    token=tokens[username])
            if status != 200 and "AlreadyInServer" not in str(body):
                die("invite join as %s returned HTTP %s %r" % (username, status, body))
            print("    + member %s joined" % username)
    for m in members():
        username = next(u for u, i in ids.items() if i == m["_id"]["user"])
        want = sorted([roles[lib.ROLE_MEMBERS[username]]])
        if sorted(m.get("roles", [])) != want:
            lib.api(base, "PATCH", "/servers/%s/members/%s" % (sid, m["_id"]["user"]),
                    {"roles": want}, token=tokens[ADMIN])

    # exactly one server invite, on #general, no expiry
    _, invites = lib.api(base, "GET", "/servers/%s/invites" % sid, token=tokens[ADMIN])
    codes = sorted(invites if isinstance(invites, list) else [])
    if not codes:
        status, body = lib.api(base, "POST", "/channels/%s/invites" % channels["general"],
                               {}, token=tokens[ADMIN])
        if status != 200:
            die("invite create returned HTTP %s" % status)
        codes = [body["_id"] if isinstance(body, dict) else body]
    for code in codes[1:]:
        lib.api(base, "DELETE", "/invites/" + code, token=tokens[ADMIN])
    print("==> %d members with roles, 1 invite" % len(members()))

    # -- 6. exact channel messages ------------------------------------------
    def repair_messages(cid, expected, label):
        expected = [(u, c, rest[0] if rest else False)
                    for (u, c, *rest) in expected]
        _, msgs = lib.api(base, "GET", "/channels/%s/messages?limit=100&sort=Oldest" % cid,
                          token=tokens[ADMIN])
        msgs = msgs or []
        current = [(m["author"], m.get("content")) for m in msgs if not m.get("system")]
        want = [(ids[u], c) for u, c, _ in expected]
        if current != want:
            for m in msgs:
                lib.api(base, "DELETE", "/channels/%s/messages/%s" % (cid, m["_id"]),
                        token=tokens[ADMIN])
            for u, c, _ in expected:
                status, body = lib.api(base, "POST", "/channels/%s/messages" % cid,
                                       {"content": c}, token=tokens[u])
                if status != 200:
                    die("send message in %s as %s: HTTP %s %r" % (label, u, status, body))
            _, msgs = lib.api(base, "GET", "/channels/%s/messages?limit=100&sort=Oldest" % cid,
                              token=tokens[ADMIN])
            msgs = msgs or []
            print("    = %s: %d messages (repaired)" % (label, len(msgs)))
        # pinned repair (skip system messages, e.g. the "message_pinned" event)
        real = [m for m in msgs if not m.get("system")]
        for i, m in enumerate(real):
            should_pin = expected[i][2]
            if should_pin and not m.get("pinned"):
                lib.api(base, "POST", "/channels/%s/messages/%s/pin" % (cid, m["_id"]),
                        token=tokens[ADMIN])
            elif not should_pin and m.get("pinned"):
                lib.api(base, "POST", "/channels/%s/messages/%s/unpin" % (cid, m["_id"]),
                        token=tokens[ADMIN])

    total = 0
    for name, expected in lib.MESSAGES.items():
        repair_messages(channels[name], expected, "#" + name)
        total += len(expected)
    print("==> %d server messages in %d text channels" % (
        total, len(lib.MESSAGES)))

    # -- 7. friendship + DM ---------------------------------------------------
    _, me = lib.api(base, "GET", "/users/@me", token=tokens[ADMIN])
    rel = next((r for r in me.get("relations", []) if r["_id"] == ids["sasha"]), None)
    if rel is None or rel["status"] != "Friend":
        _, target = lib.api(base, "GET", "/users/" + ids["sasha"], token=tokens[ADMIN])
        status, body = lib.api(base, "POST", "/users/friend",
                               {"username": "sasha#" + target["discriminator"]},
                               token=tokens[ADMIN])
        if status not in (200, 400):  # 400 = request already outgoing
            die("friend request returned HTTP %s %r" % (status, body))
        status, body = lib.api(base, "PUT", "/users/%s/friend" % ids[ADMIN],
                               token=tokens["sasha"])
        if status != 200:
            die("friend accept returned HTTP %s %r" % (status, body))
        print("    + friends: %s <-> sasha" % ADMIN)
    status, dm = lib.api(base, "GET", "/users/%s/dm" % ids["sasha"], token=tokens[ADMIN])
    if status != 200:
        die("open DM returned HTTP %s" % status)
    repair_messages(dm["_id"], lib.DM_MESSAGES, "dm:%s-sasha" % ADMIN)
    print("==> DM %s <-> sasha with %d messages" % (ADMIN, len(lib.DM_MESSAGES)))

    # -- 8. clean up sessions created by this run -----------------------------
    for token in tokens.values():
        lib.logout(base, token)
    print("SEED OK: %d users, server '%s', %d channels, %d roles, "
          "%d members, %d server messages, 1 invite, 1 DM"
          % (len(lib.USERS), lib.SERVER_NAME, len(lib.CHANNELS), len(lib.ROLES),
             len(lib.USERS), lib.SERVER_MESSAGE_COUNT))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8100")
