# SSO setup

The hub signs users in with one OpenID Connect provider per deployment (authorization code flow with PKCE,
RS256 ID tokens). It reads three things from the ID token:

- **user**: `preferred_username`, else `email`, else `sub`
- **tenant** (the client whose data the user sees): the claim named by `OIDC_TENANT_CLAIM`. Required; a token
  without it is refused.
- **role**: the `roles` claim, first exact match of `admin`, `analyst`, `read_only`; no match means `read_only`.

Settings (no dev login with SSO; the app refuses to start with both):

```
OIDC_ISSUER=...              # must equal the "issuer" in the provider's discovery document
OIDC_CLIENT_ID=...
OIDC_CLIENT_SECRET=...
OIDC_TENANT_CLAIM=...        # e.g. tid
OIDC_REDIRECT_URI=https://hub.example.com/auth/callback   # needed behind a proxy; else derived from the request
HUB_SESSION_SECRET=<32+ random characters>
```

The sign-in button on the login screen goes to `/auth/login`. Serve the hub over https: the session cookie is
marked Secure.

## Microsoft Entra ID

1. **Register the app.** Entra admin center > Identity > Applications > App registrations > New registration.
   - Name: Onboarding Hub.
   - Supported account types: *Accounts in this organizational directory only* (single tenant).
   - Redirect URI: platform **Web**, `https://hub.example.com/auth/callback`.
2. **Client secret.** The app > Certificates & secrets > New client secret. Copy the **Value** (shown once)
   into `OIDC_CLIENT_SECRET`. Note the expiry date and rotate before it.
3. **App roles.** The app > App roles > Create app role, three times. Allowed member types: Users/Groups.

   | Display name | Value |
   |---|---|
   | Admin | `admin` |
   | Analyst | `analyst` |
   | Read only | `read_only` |

4. **Assign users.** Enterprise applications > Onboarding Hub > Users and groups > Add user/group, pick a role.
   Then Properties > *Assignment required?* = **Yes**, so people with no role cannot sign in at all (otherwise
   they would get `read_only`). Assigned roles appear in the ID token's `roles` claim.
5. **Tenant claim.** Entra v2 ID tokens carry `tid`, the directory ID, so `OIDC_TENANT_CLAIM=tid` works with
   no extra setup. Everyone from one directory then lands in the same hub tenant (a GUID). That fits one
   deployment per client organisation. To serve several clients from one deployment and one directory, put
   the client in its own claim instead (for example a directory extension attribute added through a claims
   mapping policy) and point `OIDC_TENANT_CLAIM` at that claim.
6. **Settings.**

   ```
   OIDC_ISSUER=https://login.microsoftonline.com/<Directory (tenant) ID>/v2.0
   OIDC_CLIENT_ID=<Application (client) ID>
   OIDC_CLIENT_SECRET=<secret value from step 2>
   OIDC_TENANT_CLAIM=tid
   OIDC_REDIRECT_URI=https://hub.example.com/auth/callback
   ```

   Both IDs are on the app registration's Overview page. The issuer must be the `/v2.0` one, exactly as in
   `https://login.microsoftonline.com/<Directory ID>/v2.0/.well-known/openid-configuration`.

## Auth0

1. Applications > Create Application > **Regular Web Application**. In Settings, Allowed Callback URLs:
   `https://hub.example.com/auth/callback`. Credentials: Token Endpoint Authentication Method **Client Secret (Post)**.
2. User Management > Roles: create `admin`, `analyst`, `read_only` and assign them to users.
3. Actions > Library > Build Custom (Login / Post Login), then add it to the Login flow:

   ```js
   exports.onExecutePostLogin = async (event, api) => {
     api.idToken.setCustomClaim("roles", event.authorization?.roles || []);
     api.idToken.setCustomClaim("https://hub.example.com/client", event.user.app_metadata.client);
   };
   ```

   Set each user's `app_metadata.client` to the client they belong to. A user without one cannot sign in.
4. Settings: `OIDC_ISSUER=https://<your-domain>/` (with the trailing slash, as Auth0 publishes it),
   `OIDC_CLIENT_ID` and `OIDC_CLIENT_SECRET` from the app, `OIDC_TENANT_CLAIM=https://hub.example.com/client`.

## Tested against

- **node-oidc-provider 9.16.2** (panva, OpenID Certified), in CI on every push: `tests/test_oidc_real.py` starts
  it (`tests/idp/server.mjs`: one client, code flow with PKCE required, RS256 ID tokens, the tenant in a
  `client` claim, a `roles` claim, two accounts in two tenants) and drives its own login and consent pages to
  the hub's callback. Checked: right user, tenant, role and account id; the second account sees only its
  tenant; a tampered `state` and a replayed code are refused; sign-out. Locally it skips unless `node` is on
  PATH and `npm ci` has been run in `tests/idp`.
- **Microsoft Entra ID and Auth0 have not been tested.** The steps above follow their documentation; the first
  real sign-in is the test.

## Checking it without a real provider

`tests/mock_idp.py` is a small local OIDC provider (discovery, JWKS, auto-approving `/authorize`, `/token`
with PKCE). `tests/test_sso.py` runs the real sign-in flow against it over HTTP, plus wrong state, replayed
code, wrong nonce and missing tenant claim.
