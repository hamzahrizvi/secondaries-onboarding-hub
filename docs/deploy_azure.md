# Deploy to Azure

**Status: not yet run against a real subscription.** `infra/main.bicep` and the `deploy` job in
`.github/workflows/release.yml` are written but have not been compiled with the Bicep CLI or deployed. The first
run is the test.

What it creates in one resource group: a Log Analytics workspace, a storage account with an Azure Files share
(`hubdata`, 5 GiB) mounted at `/data` for the SQLite file, a Container Apps environment, and the hub as a container
app pulled from GHCR, HTTPS only, 0.25 vCPU / 0.5 GiB, 0 to 1 replicas.

## One-time setup (CEO)

Needs the Azure CLI and the GitHub CLI, signed in as an owner of the subscription and the repo.

```
# 1. Resource group, providers, and a deploy identity limited to that group
az login
az account set --subscription <SUBSCRIPTION_ID>
az provider register -n Microsoft.App
az provider register -n Microsoft.OperationalInsights
az provider register -n Microsoft.Storage
az group create -n onboarding-hub-rg -l uksouth
az ad sp create-for-rbac --name onboarding-hub-deploy --role contributor \
  --scopes /subscriptions/<SUBSCRIPTION_ID>/resourceGroups/onboarding-hub-rg --sdk-auth > sp.json

# 2. Secrets in GitHub (values never go in the repo)
gh secret set AZURE_CREDENTIALS < sp.json
gh secret set AZURE_SUBSCRIPTION_ID --body <SUBSCRIPTION_ID>
gh secret set AZURE_RESOURCE_GROUP --body onboarding-hub-rg
gh secret set HUB_SESSION_SECRET --body "$(openssl rand -hex 32)"
gh secret set OIDC_ISSUER --body https://login.microsoftonline.com/<DIRECTORY_ID>/v2.0
gh secret set OIDC_CLIENT_ID --body <APPLICATION_ID>
gh secret set OIDC_CLIENT_SECRET --body <CLIENT_SECRET_VALUE>
gh secret set OIDC_TENANT_CLAIM --body tid
rm sp.json
```

The OIDC values come from the Entra app registration in `docs/sso_setup.md`. Secret values must not contain
spaces (they are passed to the template as `name=value` pairs).

## First release

1. Actions > release > Run workflow (or push a `v*` tag). The `image` job pushes
   `ghcr.io/<owner>/secondaries-onboarding-hub:sha-<commit>`.
2. New GHCR packages are private, and the template pulls without registry credentials. Once only: GitHub >
   your profile > Packages > secondaries-onboarding-hub > Package settings > Change visibility > Public. Then
   re-run the workflow if the first deploy failed to pull.
3. The `deploy` job prints the hub URL in the run summary (`https://onboarding-hub.<region domain>`). Add
   `<URL>/auth/callback` as a Web redirect URI on the Entra app registration. The template already sets
   `OIDC_REDIRECT_URI` to that address.
4. Open the URL and sign in. `GET <URL>/healthz` answers `{"ok": true}`.

Every later release: run the workflow again. Without `AZURE_CREDENTIALS` the deploy job is skipped, not failed.

## Cost at this size

Approximate list prices in USD; check the Azure pricing calculator for your region before relying on them.

- Container Apps (consumption): each subscription gets 180,000 vCPU-seconds, 360,000 GiB-seconds and 2 million
  requests free a month. Scaled to zero when idle, light use stays inside that, so about $0. Running all month
  at 0.25 vCPU / 0.5 GiB would be roughly $14.
- Storage (Azure Files, standard LRS): billed on data used; a SQLite file of a few MB is cents a month.
- Log Analytics: the first 5 GB ingested a month is free; this app logs far less.

The first request after an idle spell waits a few seconds while a replica starts (min replicas 0). Set
`minReplicas: 1` for no cold start, at roughly the always-on cost above.

## The SQLite limit

SQLite allows one writer, so the template caps the app at one replica: it cannot scale out. The share is mounted
with `nobrl` because SMB byte-range locks do not work for SQLite; locks are then local to the one replica. During
a release the old and new revision can overlap for a few seconds; release when no one is uploading. More than one
replica, or zero-downtime releases, needs a server database (Azure Database for PostgreSQL) instead.

Back up by copying `hub.db` from the `hubdata` share (Storage account > File shares > hubdata) or with Azure
Files share snapshots.
