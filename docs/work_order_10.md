# Work order WO-10: release proof (container, real OpenID provider, Azure-ready)

From: Product owner. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-10` from `main`, in the worktree
`Downloads/Git/hub-wo10`. Runs alongside WO-8/WO-9 (which own `hub/`): change `hub/` only if a test below
proves a real bug, and keep any such change minimal. Dev never merges.

## Why

Three claims in the plan cannot be made yet: the container has never been built, SSO has only been tested
against our own mock identity provider, and there is no deploy path. Docker is not installed on this machine
and the Azure subscription and Entra tenant belong to the CEO, so: prove the container and SSO in CI on
GitHub, and make the Azure deploy one step for the CEO.

## 1. Container proved in CI

- `.github/workflows/ci.yml` gains a `container` job (ubuntu-latest): `docker build`, run the image with
  `HUB_SESSION_SECRET` set and a mounted volume for `/data`, wait for it, then check from outside:
  `GET /healthz` (add it if missing: 200 `{"ok": true}`, no auth, no tenant data) and `GET /` 200 with the CSP
  header; `docker run --rm <image> id -u` is not 0; the image has no `.env`, `tests/` or `.git`.
- Add a `.dockerignore` (`.git .venv .env *.db tests docs/screens demo scripts __pycache__ .pytest_cache uv.log`).
- Add a container `HEALTHCHECK` using Python's stdlib (no curl in slim).
- Keep the image small: report its size in the job summary.

## 2. SSO against a real, independent OpenID provider

- Use `oidc-provider` (panva/node-oidc-provider, MIT, OpenID Certified) as the identity provider in an end-to-end
  test: `tests/idp/package.json` pinning an exact version, `tests/idp/server.mjs` configuring one client
  (code flow, PKCE required, RS256 id tokens, a custom claim carrying the tenant, a `roles` claim), two
  accounts in two tenants, devInteractions on (its built-in login page) and nothing else.
- `tests/test_oidc_real.py`: start the provider (`node tests/idp/server.mjs`, random free port) and the hub
  (uvicorn, random free port) as subprocesses, then drive the real redirect flow with `httpx` (follow the
  provider's login form, consent, back to `/auth/callback`): signed in with the right tenant, role and account
  id; the second account sees only its tenant; a tampered `state` and a replayed `code` are refused; sign-out
  works. Skip with a clear reason when `node` or `tests/idp/node_modules` is missing; never skip in CI.
- CI: a `sso` job (or step) with `actions/setup-node`, `npm ci` in `tests/idp` (commit `package-lock.json`),
  then that test.
- `docs/sso_setup.md`: add "Tested against" (node-oidc-provider version, in CI) and keep the Entra/Auth0 steps.
  Say plainly that Entra itself has not been tested.

## 3. Azure, one step for the CEO

- `infra/main.bicep`: Azure Container Apps environment + app from a GHCR image, a storage account with an
  Azure Files share mounted at `/data` (SQLite), secrets for `HUB_SESSION_SECRET` and the `OIDC_*` settings,
  ingress HTTPS only, min 0 / max 1 replica (SQLite: one writer), a Log Analytics workspace.
- `.github/workflows/release.yml`: on a `v*` tag or manual run, build and push the image to
  `ghcr.io/<owner>/secondaries-onboarding-hub` (GITHUB_TOKEN, `packages: write`); a `deploy` job that runs only
  when the `AZURE_CREDENTIALS` secret exists (skipped otherwise, not failed) and deploys `infra/main.bicep` with
  `azure/login` and `azure/arm-deploy`.
- `docs/deploy_azure.md`: the exact commands the CEO runs once (create a resource group and a service
  principal, add the secrets in GitHub, run the workflow), the cost at the smallest size, and the SQLite
  one-replica limit. Mark it "not yet run against a real subscription".
- Validate what can be validated here without downloading tools (no Bicep compiler, no actionlint): parse every
  workflow YAML with Python and check job names, `needs`, permissions and the secret guard. Say in the
  hand-back what was not validated.

## Done means

Local suite still passes; the new SSO test passes locally against the real provider; the workflows parse;
README gains a "Deploy" line and an honest "Verified" list (CI builds the container; SSO tested against
node-oidc-provider; Azure template written, not yet deployed). The CI run on GitHub happens when the CEO's
coordinator pushes main. Hand-back: commit hash, test counts, what was not validated.
