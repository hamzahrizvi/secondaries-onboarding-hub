# Work order WO-2: finish the build

From: Product owner. To: Dev. Approved by: CEO, 22 Dec 2026. Branch `dev/wo-1` (same branch, merge pending). Dev never merges.
The contract in `work_order.md` stays as it is: the gate still runs against it.

1. **Tab links.** Opening `/#exceptions` (or any tab hash) must open that tab, on first load and when the hash
   changes; browser back and forward move between tabs; an unknown hash falls back to Upload. Hash changes
   while signed out show the login and then the requested tab after sign-in.
2. **SSO end to end without a real tenant.** `tests/mock_idp.py`: a tiny local OIDC provider (discovery,
   JWKS with a generated RSA key, `/authorize` that auto-approves a configured user, tenant and roles,
   `/token` that checks the code, redirect URI and PKCE verifier and returns an RS256 ID token with the nonce).
   A test that runs the hub's real `/auth/login` -> mock `/authorize` -> hub `/auth/callback` -> `/auth/me`
   flow over real HTTP (both servers on localhost ports in threads, `httpx` following redirects by hand),
   plus failure cases: wrong state, replayed code, wrong nonce, missing tenant claim. No new runtime
   dependency. `docs/sso_setup.md`: the exact Microsoft Entra ID steps (app registration, redirect URI,
   app roles admin/analyst/read_only, the `tid` claim, the env vars), and the same for Auth0 in a few lines.
3. **LLM suggester ready for a real model.** OpenAI-compatible `/chat/completions`, env `LLM_API_KEY`,
   `LLM_BASE_URL`, `LLM_MODEL`; ask for JSON only; on any error or bad output fall back to the heuristic
   and say `suggested_by: "heuristic"`. A test with a fake transport for: good JSON, JSON wrapped in a
   code fence, a target that is not in the schema (dropped), a timeout (fallback).
4. **Demo recorder.** `scripts/record_demo.py`: Playwright (dev-only dependency, install `playwright` into
   `.venv`, use `channel="msedge"`, no browser download) with `launch_persistent_context` on the ONE fixed
   profile folder `C:/Users/hrizvi/AppData/Local/Temp/cv-edge-profile` (never another folder, never a
   suffix), viewport 1280x800, `record_video_dir`. It starts on a fresh database, signs in, uploads the
   three samples (mapping confirm on the first of each, a second-quarter file that loads straight away),
   opens Portfolio, Exceptions (resolve one with a note), Audit (chain ok), and `/docs`. Short pauses so a
   viewer can read. About 2 minutes. Converts to mp4 with ffmpeg into `demo/demo.mp4`. Add a second-quarter
   sample file for one administrator so the "loads without asking" step is real. Write it; the product owner
   runs it at the end.
5. **Dev extras.** `requirements-dev.txt` (pytest, playwright). Keep `requirements.txt` runtime-only.

Hand-back: commit hash, exact test counts, what you could not do.
