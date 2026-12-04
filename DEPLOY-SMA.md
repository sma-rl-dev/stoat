# DEPLOY-SMA.md — Stoat (apps/stoat)

Deployment, reset, seed and verify instructions for the SMA tester environment.

Baseline: upstream backend tag **v0.16.5** = `7eaa89a1a38b26e359cec3c77818ac6de36e2647`
(stoatchat/stoatchat, AGPL-3.0), with the frontend repo stoatchat/for-web vendored
inside as the plain editable directory `for-web/` at tag **stoat-for-web-v0.17.0**
= `9fd140a85de494482666bd98cd00fef427ffe3da` (self-hosted's pinned frontend
commit 7e46da7 is unfetchable; v0.18.x is unvalidated by self-hosted).
Tooling is committed on branch `tester-env-baseline` in the fork
https://github.com/sma-rl-dev/stoat, directly on top of `7eaa89a1`.

## Commands (run from the app root, i.e. apps/stoat)

```bash
# Full clean deploy: render config for the browser origin, build the backend
# image (Dockerfile.tester-env: all 8 Rust service binaries) and the for-web
# image, start the 16-container stack, create the fixed admin user.
TESTER_ENV_BROWSER_ORIGIN=http://host.docker.internal:8100 ./tester-env deploy

# Reset to a clean slate: docker compose down -v of THIS project only
# (containers + named volumes). Images are kept.
./tester-env reset

# Seed deterministic data ("Harbor Watch" marine/sailing community) via the
# scripted HTTP API. Idempotent: re-running repairs the exact seeded state.
./tester-env seed

# Verify: 56 deterministic assertions through the authenticated API
# (exact server/channel/role/member/message/DM/invite/friendship state).
# Exits non-zero on any mismatch, including stray entities.
./tester-env verify

# Auxiliary: ./tester-env status | logs | stop
# Parallel/isolated runs: ./tester-env --run-id <id> [--port <n>] <cmd>
#   (RUN_ID only scopes the compose project name; the image name is NOT
#   scoped by RUN_ID. IMAGE_TAG / IMAGE_TAG_WEB override image names.)
```

## ORIGIN CAVEAT (read before browser runs)

The app bakes absolute API/ws/media origins into the web client at container
start, from `TESTER_ENV_BROWSER_ORIGIN` (alias `BASE_URL`), defaulting to
`http://localhost:<port>`. The default render is fine for a host-side browser,
but **the browser MCP container cannot reach `localhost`**: for any
reset->deploy cycle that will be checked from the browser container you MUST
export the browser-visible origin:

```bash
cd apps/stoat
TESTER_ENV_BROWSER_ORIGIN=http://host.docker.internal:8100 ./tester-env deploy && \
TESTER_ENV_BROWSER_ORIGIN=http://host.docker.internal:8100 ./tester-env seed && \
TESTER_ENV_BROWSER_ORIGIN=http://host.docker.internal:8100 ./tester-env verify
# prelude: ./tester-env reset
```

`scripts/rl-env` scenario runs export the bridge-gateway origin themselves
(see docs/APP_CLI_PATTERN.md); manual browser checks use
`http://host.docker.internal:<port>`.

## Port and credentials

- Stack URL: **http://localhost:8100/** (`--port`/`PORT` to change; only caddy
  is published on the host, all other services stay internal).
- Login: **stoat-admin@stoat.local / StoatAdmin!2026** (username `stoatadmin`,
  onboarded, owner of Harbor Watch). Open registration is enabled
  (invite_only=false, no SMTP/captcha), so scenario users can also self-register.
- Seeded users (all fixed passwords, see `tester-env-seed.json`):
  sasha / HarborSasha!2026, jules / HarborJules!2026, mateo / HarborMateo!2026
  (emails `<username>@stoat.local`).

## Build and ref facts

- Refs pinned by the deployer:
  - backend stoatchat/stoatchat tag v0.16.5 @ `7eaa89a1a38b26e359cec3c77818ac6de36e2647`
    (the exact ref stoatchat/self-hosted pins; self-hosted main @ `0c740a74062b0d0a082e8977c2e3302ccb2b9251`
    was used only as the compose packaging reference),
  - frontend stoatchat/for-web tag stoat-for-web-v0.17.0 @ `9fd140a85de494482666bd98cd00fef427ffe3da`,
    vendored as the plain editable dir `for-web/` (its `.git` removed);
    its submodules are vendored as plain dirs too — stoat.js @ `e88f6aa2`,
    solid-livekit-components @ `a67176da`. The internal `packages/client/assets`
    submodule (git.stoatinternal.com, update=none) is left empty on purpose:
    `copyAssets.mjs` then falls back to `scripts/assets_fallback` at build time.
  - whitelabel assets vendored in `tester-env.d/assets/` at the self-hosted pin
    (`e091f5a5`).
- Images: `Dockerfile.tester-env` (rust:1.92.0-slim-trixie builder + debian:13-slim
  runtime with libdav1d7; BuildKit cache mounts `stoat-cargo-registry` /
  `stoat-cargo-target`) builds every backend binary (delta, bonfire, autumn,
  january, gifbox, crond, pushd, voice-ingress) into ONE image;
  `docker-compose.tester-env.yml` selects the per-service binary via `command:`.
  The web image builds from `for-web/Dockerfile` (context `./for-web`).
- Measured build times (28 cores): cold ~13 min total (backend 642 s + web 131 s);
  cached no-change rebuild ~3 s; the cargo cache mounts make interrupted cold
  builds resume and small mutations cheap to rebuild.
- Default image names: `tester-env-stoat:dev` (+ `-web`); `IMAGE_TAG` honours
  content-addressed tags from scripts/rl-env. `RUN_ID` only scopes the compose
  project (containers/volumes), never the image names.
- Reset = `docker compose down -v` of this compose project only; images and
  other projects are untouched. No direct `docker rm/stop/kill`, no prune.
- `tester-env.d/generated/` is git-ignored: Revolt.toml, stoat.json and env.web
  are rendered per-origin at every deploy from the `.in` templates.
- Resource footprint: 16 containers, ~627 MiB RAM total. Infra images pulled as
  published (mongo:8, valkey/valkey:9, rabbitmq:4, pgsty/silo, pgsty/mc, caddy,
  ghcr.io/stoatchat/livekit-server:v1.9.14); livekit UDP/TCP ranges stay
  internal (voice media out of scope).

## Verification evidence (2026-12-04, recorded in status/apps/stoat.toml)

- build_passed: reset->deploy proven (18 s redeploy on kept images, fresh DB);
  stack reachable at http://localhost:8100/ with a healthy `/api/`.
- browser_smoke PASS (vision browser-checker, 2026-12-04): Stoat client renders
  at http://host.docker.internal:8100/, login as stoat-admin works, created
  server "Smoke Guild", sent "hello from smoke" in # General, message visibly
  rendered (stoatadmin, Today 7:34 AM). The stray was removed by the
  seed-cycle reset; verify asserts the exact server set.
- data_seed PASS (seed-engineer + browser-checker, 2026-12-04): Harbor Watch
  community — 4 users, 1 server, 5 channels (general, announcements,
  trip-reports, gear-swap, voice-enabled dock-talk), 2 roles (Skipper:
  stoatadmin+sasha; Crew: jules+mateo), 13 server messages + 2-message DM
  stoatadmin<->sasha, 1 invite, friendship stoatadmin<->sasha.
  `./tester-env verify` => RESULT: PASS checks=56 failures=0 (exit 0).
- Determinism: 2 full reset->deploy->seed->verify cycles plus 1 idempotent
  re-seed, all byte-identical (verify sha256
  `3bfb3e743afd98dd5de595f2a11320fc6252471246878d070b47c544ecf500f5`);
  the pre-reset "Smoke Guild" stray correctly failed verify before reset.
- Browser seed verification PASS: exactly 1 server Harbor Watch, exactly the
  5 channels, announcements shows 3 messages with the pinned
  "Welcome to Harbor Watch! Weather briefings are posted here every Friday.",
  general 4 messages (Mateo/Jules/Sasha/Ruth), member list 4 members, DM
  @ sasha with 2 messages visible. The friends-list sub-check was not
  visually reachable (tab unresponsive in that session); the friendship is
  asserted by the API verify.
- Self-containment: deployment reproduced from a fresh clone of this branch at
  the submodule path (fork-integrator, 2026-12-04): after `./tester-env stop`
  of the prospect stack, `TESTER_ENV_BROWSER_ORIGIN=http://host.docker.internal:8100
  ./tester-env deploy --run-id fork-integrate && ... seed && ... verify` from
  apps/stoat passed with RESULT: PASS checks=56 failures=0; the fork-integrate
  stack was then stopped and no stoat containers were left running.
