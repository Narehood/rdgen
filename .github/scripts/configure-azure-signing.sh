#!/usr/bin/env bash
# Run in an authenticated Azure Cloud Shell (Bash). No private key is exported.
set -euo pipefail

subscription_id=d009510a-e558-4b12-b470-b3658bfabbb7
expected_tenant=2e4567d6-7c93-4a9f-bab0-3852f504f54f
resource_group=qutzl-code-signing
identity_name=github-rdgen-signing
account_name=qutzlsigning
profile_name=qutzl-public
subject='repo:Narehood@9357321/rdgen@1295678264:environment:windows-signing'

# Select the existing signing subscription and verify the tenant before mutations.
az account set --subscription "$subscription_id"
actual_tenant=$(az account show --query tenantId --output tsv)
if [ "$actual_tenant" != "$expected_tenant" ]; then
  printf 'The signing subscription is in an unexpected tenant; nothing was changed.\n' >&2
  exit 1
fi

# Verify the existing profile before creating anything.
profile_scope=$(az resource show --resource-group "$resource_group" \
  --resource-type Microsoft.CodeSigning/codeSigningAccounts/certificateProfiles \
  --name "$account_name/$profile_name" --query id --output tsv)

if ! az identity show --resource-group "$resource_group" --name "$identity_name" --output none 2>/dev/null; then
  az identity create --resource-group "$resource_group" --name "$identity_name" --location eastus --output none
fi
principal_id=$(az identity show --resource-group "$resource_group" --name "$identity_name" --query principalId --output tsv)
client_id=$(az identity show --resource-group "$resource_group" --name "$identity_name" --query clientId --output tsv)

if ! az identity federated-credential show --resource-group "$resource_group" \
  --identity-name "$identity_name" --name rdgen-windows-signing --output none 2>/dev/null; then
  az identity federated-credential create --resource-group "$resource_group" \
    --identity-name "$identity_name" --name rdgen-windows-signing \
    --issuer https://token.actions.githubusercontent.com \
    --subject "$subject" --audiences api://AzureADTokenExchange --output none
fi

actual_subject=$(az identity federated-credential show --resource-group "$resource_group" \
  --identity-name "$identity_name" --name rdgen-windows-signing --query subject --output tsv)
if [ "$actual_subject" != "$subject" ]; then
  if [ "$actual_subject" = 'repo:Narehood/rdgen:environment:windows-signing' ]; then
    az identity federated-credential update --resource-group "$resource_group" \
      --identity-name "$identity_name" --name rdgen-windows-signing \
      --issuer https://token.actions.githubusercontent.com \
      --subject "$subject" --audiences api://AzureADTokenExchange --output none
  else
    printf 'Existing federation trusts a different subject; it was preserved.\n' >&2
    exit 1
  fi
fi

actual_issuer=$(az identity federated-credential show --resource-group "$resource_group" \
  --identity-name "$identity_name" --name rdgen-windows-signing --query issuer --output tsv)
actual_audiences=$(az identity federated-credential show --resource-group "$resource_group" \
  --identity-name "$identity_name" --name rdgen-windows-signing --query "join(',', audiences)" --output tsv)
if [ "$actual_issuer" != 'https://token.actions.githubusercontent.com' ] || \
   [ "$actual_audiences" != 'api://AzureADTokenExchange' ]; then
  printf 'Existing federation has an unexpected issuer or audience; it was preserved.\n' >&2
  exit 1
fi

role_id=$(az role definition list --name 'Artifact Signing Certificate Profile Signer' --query '[0].id' --output tsv)
test -n "$role_id"
assignments=$(az role assignment list --scope "$profile_scope" \
  --role "$role_id" --query "length([?principalId=='$principal_id'])" --output tsv)
if [ "$assignments" = 0 ]; then
  az role assignment create --assignee-object-id "$principal_id" --assignee-principal-type ServicePrincipal \
    --role "$role_id" --scope "$profile_scope" --output none
fi

printf 'RDGen Azure identity configured. AZURE_CLIENT_ID=%s\n' "$client_id"
printf 'Set this client ID in the windows-signing GitHub environment, then enable WINDOWS_SIGNING_ENABLED.\n'
