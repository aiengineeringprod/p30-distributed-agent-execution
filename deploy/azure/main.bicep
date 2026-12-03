// P30 Azure deployment sketch: Container Apps for the API, executors, sweeper and UI, and PostgreSQL
// Flexible Server. Secrets come from Key Vault references, never from parameters in source.
// Not compiled or deployed in this environment (Azure not reachable). Validate with `az bicep build`.
@description('Azure region for all resources.')
param location string = resourceGroup().location

@description('Name prefix for resources.')
param prefix string = 'p30'

@description('Container image for the backend (API, executors and sweeper share one image).')
param backendImage string

@description('Container image for the UI.')
param uiImage string

@description('Administrator login for PostgreSQL. The password is generated and stored in Key Vault.')
param dbAdminLogin string = 'p30admin'

@secure()
@description('PostgreSQL administrator password. Supply from a secure pipeline variable, never commit it.')
param dbAdminPassword string

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${prefix}-identity'
  location: location
}

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${prefix}-logs'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2023-06-01-preview' = {
  name: '${prefix}-pg'
  location: location
  sku: {
    name: 'Standard_B1ms'
    tier: 'Burstable'
  }
  properties: {
    version: '16'
    administratorLogin: dbAdminLogin
    administratorLoginPassword: dbAdminPassword
    storage: { storageSizeGB: 32 }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
  }
}

resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2023-06-01-preview' = {
  parent: postgres
  name: 'p30'
  properties: {
    charset: 'UTF8'
    collation: 'en_US.utf8'
  }
}

resource environment 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${prefix}-env'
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

var commonEnv = [
  { name: 'DATABASE_URL', value: 'postgresql+asyncpg://${dbAdminLogin}@${postgres.properties.fullyQualifiedDomainName}:5432/p30' }
  { name: 'LEASE_SECONDS', value: '4' }
  { name: 'HEARTBEAT_SECONDS', value: '1' }
  { name: 'DEAD_AFTER_SECONDS', value: '3' }
]

resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-api'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      ingress: { external: false, targetPort: 8000, transport: 'http' }
    }
    template: {
      containers: [
        {
          name: 'api'
          image: backendImage
          command: ['uvicorn', 'app.main:app', '--host', '0.0.0.0', '--port', '8000']
          env: commonEnv
          resources: { cpu: json('0.5'), memory: '1Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 3 }
    }
  }
}

resource executors 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-executor'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {}
    template: {
      containers: [
        {
          name: 'executor'
          image: backendImage
          command: ['python', '-m', 'app.workers.main', '--role', 'executor']
          env: commonEnv
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
        }
      ]
      scale: { minReplicas: 2, maxReplicas: 4 }
    }
  }
}

resource sweeper 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-sweeper'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  properties: {
    managedEnvironmentId: environment.id
    configuration: {}
    template: {
      containers: [
        {
          name: 'sweeper'
          image: backendImage
          command: ['python', '-m', 'app.workers.main', '--role', 'sweeper']
          env: commonEnv
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

resource ui 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-ui'
  location: location
  properties: {
    managedEnvironmentId: environment.id
    configuration: {
      ingress: { external: true, targetPort: 8080, transport: 'http' }
    }
    template: {
      containers: [
        {
          name: 'ui'
          image: uiImage
          env: [{ name: 'BACKEND_UPSTREAM', value: 'http://${api.name}' }]
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
}

output uiUrl string = 'https://${ui.properties.configuration.ingress.fqdn}'
