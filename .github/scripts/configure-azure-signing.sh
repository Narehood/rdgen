#!/usr/bin/env bash
# Run in an authenticated Azure Cloud Shell (Bash). No private key is exported.
set -euo pipefail

resource_group=qutzl-code-signing
identity_name=github-rdgen-signing
account_name=qutzlsigning
profile_name=qutzl-public
subject='repo:Narehood/rdgen:environment:windows-signing'

# Verify the existing profile in the selected subscription before creating
# anything. Use az account set --subscription <id> first if necessary.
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
  printf 'Existing federation trusts a different subject; it was preserved.\n' >&2
  exit 1
fi

role_id=$(az role definition list --name 'Artifact Signing Certificate Profile Signer' --query '[0].id' --output tsv)
test -n "$role_id"
assignments=$(az role assignment list --assignee "$principal_id" --scope "$profile_scope" \
  --role "$role_id" --query 'length(@)' --output tsv)
if [ "$assignments" = 0 ]; then
  az role assignment create --assignee-object-id "$principal_id" --assignee-principal-type ServicePrincipal \
    --role "$role_id" --scope "$profile_scope" --output none
fi

printf 'RDGen Azure identity configured. AZURE_CLIENT_ID=%s\n' "$client_id"
printf 'Set this client ID in the windows-signing GitHub environment, then enable WINDOWS_SIGNING_ENABLED.\n'
