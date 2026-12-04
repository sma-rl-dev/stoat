#!/usr/bin/env python3
"""Deterministic seed verification for the Stoat tester-env stack.

Asserts the exact "Harbor Watch" seed state through the authenticated Revolt
HTTP API and the bonfire websocket Ready event (the same bootstrap the web
client uses). Strays - extra servers, channels, members, roles, invites,
relationships, DMs or messages - fail verification. Output is byte-for-byte
stable across reset->deploy->seed cycles: server-assigned ids, timestamps,
discriminators and invite codes are resolved at run time and never printed.
"""
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import stoat_seedlib as lib

ADMIN = lib.ADMIN
failures = []
checks = 0


def check(label, ok, detail=""):
    global checks
    checks += 1
    print("    %s %s" % ("OK " if ok else "FAIL", label)
          + ((" [%s]" % detail) if detail and not ok else ""))
    if not ok:
        failures.append(label)


def main(base):
    tokens, ids = {}, {}

    print("==> Login works for every fixed credential")
    for username, (email, password, _, _) in lib.USERS.items():
        token = lib.login(base, email, password, name="tester-env verify")
        check("login %s" % username, token is not None)
        if token is None:
            print("RESULT: FAIL checks=%d failures=%d" % (checks, len(failures) + 1))
            return 1
        tokens[username] = token
        _, me = lib.api(base, "GET", "/users/@me", token=token)
        ids[me["_id"]] = username

    print("==> Fixed users (self view)")
    for username, (_, _, display, _) in lib.USERS.items():
        _, me = lib.api(base, "GET", "/users/@me", token=tokens[username])
        check("user %s display name" % username,
              me.get("display_name") == display,
              "expected %r, got %r" % (display, me.get("display_name")))

    print("==> Admin client bootstrap (websocket Ready event)")
    ready = lib.ws_ready(base, tokens[ADMIN])
    servers = ready.get("servers", [])
    names = sorted(s.get("name") for s in servers)
    check("exactly 1 server", len(servers) == 1,
          "expected ['%s'], found %r" % (lib.SERVER_NAME, names))
    server = servers[0] if len(servers) == 1 else None
    if server is None:
        finish()
        return 1
    sid = server["_id"]
    check("server name", server.get("name") == lib.SERVER_NAME)
    check("server description", server.get("description") == lib.SERVER_DESCRIPTION,
          "got %r" % server.get("description"))
    check("server owner is %s" % ADMIN, server.get("owner") in ids
          and ids[server["owner"]] == ADMIN)

    status, sobj = lib.api(base, "GET", "/servers/%s?include_channels=true" % sid,
                           token=tokens[ADMIN])
    chans = sobj.get("channels", [])
    got = {c["name"]: c for c in chans}
    check("exactly %d channels" % len(lib.CHANNELS), len(chans) == len(lib.CHANNELS),
          "found %r" % sorted(got))
    check("channel names", sorted(got) == sorted(lib.CHANNELS))
    for name, (ctype, desc) in sorted(lib.CHANNELS.items()):
        c = got.get(name, {})
        # Stoat voice channels are text channels with a "voice" field set.
        has_voice = c.get("voice") is not None
        check("channel %s is %s" % (name, "voice-enabled" if ctype == "Voice"
                                    else "text only"),
              has_voice == (ctype == "Voice"),
              "voice=%r" % c.get("voice"))
        check("channel %s type" % name, c.get("channel_type") == "TextChannel",
              "got %r" % c.get("channel_type"))
        check("channel %s description" % name, c.get("description") == desc,
              "got %r" % c.get("description"))

    print("==> Roles and membership")
    _, sobj = lib.api(base, "GET", "/servers/" + sid, token=tokens[ADMIN])
    roles = sobj.get("roles", {})
    by_name = {r["name"]: (rid, r) for rid, r in roles.items()}
    check("exactly %d roles" % len(lib.ROLES), len(roles) == len(lib.ROLES),
          "found %r" % sorted(by_name))
    for name, (colour, hoist) in sorted(lib.ROLES.items()):
        if name not in by_name:
            check("role %s present" % name, False, "missing")
            continue
        role = by_name[name][1]
        check("role %s colour" % name, role.get("colour") == colour,
              "got %r" % role.get("colour"))
        check("role %s hoist" % name, role.get("hoist", False) == hoist,
              "got %r" % role.get("hoist"))
    status, body = lib.api(base, "GET", "/servers/%s/members" % sid,
                          token=tokens[ADMIN])
    members = body["members"] if status == 200 else []
    member_names = sorted(ids.get(m["_id"]["user"], m["_id"]["user"])
                          for m in members)
    check("exactly %d members" % len(lib.USERS), len(members) == len(lib.USERS),
          "found %r" % member_names)
    for m in members:
        username = ids.get(m["_id"]["user"])
        want_name = lib.ROLE_MEMBERS.get(username)
        if want_name is None or want_name not in by_name:
            check("member %s role %s" % (username, want_name), False,
                  "role missing")
            continue
        want = [by_name[want_name][0]]
        check("member %s has role %s" % (username, want_name),
              sorted(m.get("roles", [])) == sorted(want),
              "expected role %s, got %d role(s)"
              % (want_name, len(m.get("roles", []))))

    print("==> Channel messages (author + content sequence)")
    for name, expected in sorted(lib.MESSAGES.items()):
        _, msgs = lib.api(base, "GET", "/channels/%s/messages?limit=100&sort=Oldest"
                          % got[name]["_id"], token=tokens[ADMIN])
        msgs = [m for m in (msgs or []) if not m.get("system")]
        current = [(ids.get(m["author"], m["author"]), m.get("content"))
                   for m in msgs]
        want = [(u, c) for u, c, _ in expected]
        check("#%s: %d messages exact" % (name, len(want)), current == want,
              "expected %r, got %r" % (want, current))
        pins = [i for i, m in enumerate(msgs) if m.get("pinned")]
        want_pins = [i for i, (_, _, p) in enumerate(expected) if p]
        check("#%s pinned message position" % name, pins == want_pins,
              "expected %r, got %r" % (want_pins, pins))

    print("==> Server invite")
    _, invites = lib.api(base, "GET", "/servers/%s/invites" % sid, token=tokens[ADMIN])
    check("exactly 1 server invite",
          isinstance(invites, list) and len(invites) == 1,
          "found %d" % (len(invites) if isinstance(invites, list) else -1))

    print("==> Relationships")
    for username in lib.USERS:
        _, me = lib.api(base, "GET", "/users/@me", token=tokens[username])
        rels = me.get("relations", [])
        if username in (ADMIN, "sasha"):
            other = "sasha" if username == ADMIN else ADMIN
            ok = (len(rels) == 1 and ids.get(rels[0]["_id"]) == other
                  and rels[0]["status"] == "Friend")
            check("%s <-> %s are friends (and no other relationships)" % (username, other),
                  ok, "got %r" % [(ids.get(r["_id"], r["_id"]), r["status"]) for r in rels])
        else:
            check("%s has no relationships" % username, len(rels) == 0,
                  "got %r" % [(ids.get(r["_id"], r["_id"]), r["status"]) for r in rels])

    print("==> Direct messages")
    _, dms = lib.api(base, "GET", "/users/dms", token=tokens[ADMIN])
    dms = [d for d in (dms or []) if d.get("channel_type") == "DirectMessage"]
    check("exactly 1 DM channel for %s" % ADMIN, len(dms) == 1, "found %d" % len(dms))
    if len(dms) == 1:
        dm = dms[0]
        check("DM recipients are %s and sasha" % ADMIN,
              sorted(ids.get(r, r) for r in dm.get("recipients", []))
              == sorted([ADMIN, "sasha"]),
              "got %r" % [ids.get(r, r) for r in dm.get("recipients", [])])
        _, msgs = lib.api(base, "GET", "/channels/%s/messages?limit=100&sort=Oldest"
                          % dm["_id"], token=tokens[ADMIN])
        current = [(ids.get(m["author"], m["author"]), m.get("content"))
                   for m in (msgs or []) if not m.get("system")]
        check("DM messages exact", current == lib.DM_MESSAGES,
              "expected %r, got %r" % (lib.DM_MESSAGES, current))
    _, dms2 = lib.api(base, "GET", "/users/dms", token=tokens["sasha"])
    dms2 = [d for d in (dms2 or []) if d.get("channel_type") == "DirectMessage"]
    check("exactly 1 DM channel for sasha", len(dms2) == 1, "found %d" % len(dms2))

    for token in tokens.values():
        lib.logout(base, token)
    return finish()


def finish():
    print("==> Summary: %d checks, %d failures" % (checks, len(failures)))
    if failures:
        print("RESULT: FAIL checks=%d failures=%d" % (checks, len(failures)))
        return 1
    print("RESULT: PASS checks=%d failures=0" % checks)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8100"))
