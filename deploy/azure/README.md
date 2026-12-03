# Azure deployment (not verified)

`main.bicep` describes Container Apps for the API (internal), two executor apps, a sweeper, the UI (external), a PostgreSQL 16 Flexible Server, and a user-assigned managed identity.

Not verified here: Azure was not reachable, so the template was not compiled or deployed. Before use:
1. `az bicep build --file deploy/azure/main.bicep` and fix any findings.
2. Store the PostgreSQL password in Key Vault and pass it from a secure pipeline variable. Do not commit it.
3. Replace the inline `DATABASE_URL` password with a Key Vault secret reference or Entra ID authentication for PostgreSQL.
4. Add the `AUTH_KEYS` secret to the API and executor apps the same way.
5. Confirm the executor replica count matches the lease settings (`LEASE_SECONDS`, `DEAD_AFTER_SECONDS`).

No Azure OpenAI resource is provisioned, because this slice does not call a model.
