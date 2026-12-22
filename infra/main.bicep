// Secondaries Onboarding Hub on Azure Container Apps. Deployed by .github/workflows/release.yml; see
// docs/deploy_azure.md. Not yet run against a real subscription.

@description('Image to run, e.g. ghcr.io/<owner>/secondaries-onboarding-hub:sha-<commit>')
param image string
param location string = resourceGroup().location
@description('Container app name; also the first label of its URL')
param name string = 'onboarding-hub'
@secure()
param sessionSecret string
@secure()
param oidcIssuer string
@secure()
param oidcClientId string
@secure()
param oidcClientSecret string
@secure()
param oidcTenantClaim string

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${name}-logs'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: take('hub${uniqueString(resourceGroup().id)}', 24)
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    supportsHttpsTrafficOnly: true
  }
}

resource share 'Microsoft.Storage/storageAccounts/fileServices/shares@2023-05-01' = {
  name: '${storage.name}/default/hubdata'
  properties: { shareQuota: 5 }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${name}-env'
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

resource envStorage 'Microsoft.App/managedEnvironments/storages@2024-03-01' = {
  parent: env
  name: 'hubdata'
  properties: {
    azureFile: {
      accountName: storage.name
      accountKey: storage.listKeys().keys[0].value
      shareName: 'hubdata'
      accessMode: 'ReadWrite'
    }
  }
  dependsOn: [share]
}

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: name
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        allowInsecure: false // http is redirected to https
      }
      secrets: [
        { name: 'session-secret', value: sessionSecret }
        { name: 'oidc-issuer', value: oidcIssuer }
        { name: 'oidc-client-id', value: oidcClientId }
        { name: 'oidc-client-secret', value: oidcClientSecret }
        { name: 'oidc-tenant-claim', value: oidcTenantClaim }
      ]
    }
    template: {
      containers: [
        {
          name: 'hub'
          image: image
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: [
            { name: 'HUB_SESSION_SECRET', secretRef: 'session-secret' }
            { name: 'OIDC_ISSUER', secretRef: 'oidc-issuer' }
            { name: 'OIDC_CLIENT_ID', secretRef: 'oidc-client-id' }
            { name: 'OIDC_CLIENT_SECRET', secretRef: 'oidc-client-secret' }
            { name: 'OIDC_TENANT_CLAIM', secretRef: 'oidc-tenant-claim' }
            // Behind the ingress proxy the app sees http, so the callback URL is set here, not derived
            { name: 'OIDC_REDIRECT_URI', value: 'https://${name}.${env.properties.defaultDomain}/auth/callback' }
          ]
          volumeMounts: [{ volumeName: 'data', mountPath: '/data' }]
        }
      ]
      // SQLite has one writer: never more than one replica. Scales to zero when idle.
      scale: { minReplicas: 0, maxReplicas: 1 }
      volumes: [
        {
          name: 'data'
          storageType: 'AzureFile'
          storageName: envStorage.name
          // the image runs as uid 1000; nobrl because SQLite's byte-range locks fail on SMB (locks stay local: one replica only)
          mountOptions: 'uid=1000,gid=1000,nobrl'
        }
      ]
    }
  }
}

output url string = 'https://${app.properties.configuration.ingress.fqdn}'
