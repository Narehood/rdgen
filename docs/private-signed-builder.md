# Private signed RustDesk builder

This deployment builds public, attended-support clients for Windows x64 and
macOS x64/Apple Silicon. The clients accept incoming connections only, require
click approval for every session, and disable password access, including the
logon-screen password exception. These options are compiled into the application
before native signing. Changing or deleting a sidecar configuration does not
change this policy.

The default Qutzl Support preset comes from the supplied incoming-only CLIENT
configuration, including its icon/logo, dark theme, company name, and permissions.
It uses `remote.qutzl.net` and the approved public server key. The obsolete
1.4.9 version selection is replaced by the current stable release selection.
Windows keeps the `qutzlsupport-win64` download name; selecting macOS uses
`qutzlsupport` with the architecture suffix. The bidirectional technician
configuration is excluded from the public preset.

Built-in update notifications and automatic updating are disabled. The compiled
override sets `allow-auto-update=N`; the public flow cannot enable the custom
update-server patch. Distribute newer versions as fresh signed downloads until
an update mechanism that verifies the custom release and preserves its policy
is implemented and tested.

The generator and its API remain private behind NetBird and authentication.
Optional public GitHub Releases contain only the signed downloads, checksums,
and corresponding patched source. They never expose the generator or its data
volume. Keep technician builds in a separate private build/distribution flow.
All intermediate artifacts in a public GitHub repository must be treated as
public, even if they require a GitHub login to download.

## Deploy the container

For Portainer on Docker Standalone, use `portainer-stack.yml` in **Stacks →
Add stack → Web editor**. It uses a prebuilt GHCR image and explicit environment
variables, so there is no local build or `env_file` path to resolve. Configure
the stack variables in Portainer or use **Load variables from .env file**.

This stack is configured for `https://rdgen.qutzl.net`. Route that hostname
through your existing private proxy to the container's port 8000. The default
host binding is loopback; if the proxy reaches the host through NetBird, set
`RDGEN_BIND_IP` to that host's NetBird address. Keep the hostname/proxy private.

The container workflow publishes `ghcr.io/narehood/rdgen:<full-commit-SHA>` after
the unit and container checks pass. `latest` is updated only from `master`.
The stack defaults to a tested image digest. The published RDGen image has
been verified as anonymously pullable, so Portainer needs no registry login.
The image contains source code, not deployment credentials.

The instructions below also describe the regular Docker Compose deployment.

1. Clone this repository onto the Docker host. Copy `.env.example` to `.env`.
2. Generate a different random value for `SECRET_KEY`, `RDGEN_PASSWORD`,
   `RDGEN_API_TOKEN`, `RDGEN_RUNNER_TOKEN`, and `ZIP_PASSWORD`. For each, run:

   ```sh
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

   On the Linux Docker host, restrict `.env` to the owner with `chmod 600 .env`.

3. Set `GHBEARER` to a fine-grained GitHub token restricted to this repository,
   with Actions read/write and Contents read. The backend dispatches existing
   workflows; it does not need permission to edit workflow files.
4. Set `RUSTDESK_SERVER` and `RUSTDESK_PUBLIC_KEY` to the public ID-server hostname
   and contents of `id_ed25519.pub`. Never use `id_ed25519`, the private server key.
   The form pre-fills these values. Public-support builds reject an empty server
   or key instead of silently using the public RustDesk infrastructure.
5. Set `GENURL`, `ALLOWED_HOSTS`, and `CSRF_TRUSTED_ORIGINS` to the private builder
   URL. `ALLOWED_HOSTS` is comma-separated, with no URL scheme; trusted origins
   are space-separated complete origins. Include `127.0.0.1` for the health check.
6. Leave `RDGEN_BIND_IP=127.0.0.1` when using a local reverse proxy accessible
   through NetBird, or bind directly to the host's NetBird address. Set
   `PROTOCOL=http` only when the actual private URL uses HTTP over NetBird;
   otherwise keep HTTPS. Do not publish this container on a public interface.
7. Run `docker compose up -d --build`. The unprivileged container migrates its
   persistent database at startup. Its database, build outputs, images, and
   temporary configuration archives all live in the `rdgen-data` volume.

The UI uses `RDGEN_USERNAME`/`RDGEN_PASSWORD` through browser authentication.
API clients supply `Authorization: Bearer <RDGEN_API_TOKEN>`. Transfer jobs use
a different `RDGEN_RUNNER_TOKEN`; that token cannot submit builds or use the UI.
Basic-authenticated browser requests retain Django CSRF protection.

Back up the data volume and `.env` through your normal private backup process.
Neither belongs in a public repository or public download directory.

## Connect private transfers

Only the initial fetch job and the final delivery job join NetBird. Compilation,
packaging, and signing jobs receive no NetBird setup key. Fetching validates the
configuration, pins the selected official RustDesk release to one commit, and
copies branding into workflow artifacts. Builds use those artifacts locally.

Create a reusable setup key with ephemeral peers and auto-assignment to a
dedicated `rdgen-transfer` group. Restrict that group's access to the RDGen peer
and its one HTTP(S) port. Remove or narrow any broader All-to-All policy that
would also grant these CI peers access. Ephemeral peers expire after they go
offline; transfer jobs also disconnect on completion/failure.

Configure these repository secrets:

| Secret | Value |
| --- | --- |
| `GENURL` | The complete private builder URL, matching `.env` |
| `ZIP_PASSWORD` | The same archive password as `.env` |
| `RDGEN_RUNNER_TOKEN` | The same runner token as `.env` |
| `NETBIRD_SETUP_KEY` | The restricted, reusable ephemeral setup key |
| `NETBIRD_MANAGEMENT_URL` | Optional; defaults to NetBird Cloud |

Set repository variables `RUSTDESK_SERVER` and `RUSTDESK_PUBLIC_KEY` to the same
approved public endpoint and public key as `.env`. The fetch job rejects a
configuration targeting a different server/key before compilation or signing.

## Configure Windows signing

Reuse the existing `qutzlsigning` account and `qutzl-public` certificate profile.
Create a separate managed identity named `github-rdgen-signing`; do not reuse
the XCP-ng identity. Grant it Artifact Signing Certificate Profile Signer.
The command-line helper grants this role at the `qutzl-public` profile scope.
For a portal-only setup, the signing account's IAM page assigns the role at
`qutzlsigning` account scope, covering all certificate profiles in that account.
The current RDGen setup uses this portal route.

Create a GitHub environment named `windows-signing`, restricted to deployments
from the `master` branch. Azure federation must trust that environment:

```text
Issuer: https://token.actions.githubusercontent.com
Audience: api://AzureADTokenExchange
Subject: repo:Narehood@9357321/rdgen@1295678264:environment:windows-signing
```

Immutable subjects are enabled for this repository. This subject includes its
owner and repository IDs; do not copy a subject from another repository.
The client signing workflow also checks the repository and branch before signing.

For the portal-only route:

1. Create a user-assigned managed identity named `github-rdgen-signing` in the
   `Qutzl` subscription, `qutzl-code-signing` resource group, and East US region.
   Leave isolation scope and resource restrictions at None.
2. On that identity, open Federated credentials and add a GitHub credential.
   Use owner `Narehood` with owner ID `9357321`, repository `rdgen` with ID
   `1295678264`, entity Environment, and environment name `windows-signing`.
   Name the credential `rdgen-windows-signing`. Confirm the generated subject
   matches the value above and keep the issuer and audience shown above.
3. Open `qutzlsigning` > Access control (IAM) > Add role assignment. Select
   Artifact Signing Certificate Profile Signer, assign access to Managed identity,
   and select `github-rdgen-signing` under user-assigned managed identities.
   Review and assign the role. Allow for Azure role propagation before testing.
4. Save the identity's Client ID as `AZURE_CLIENT_ID` on the GitHub
   `windows-signing` environment. No client secret is needed.

As an alternative, the identity, federation, and profile-scoped role assignment
can be created by running `.github/scripts/configure-azure-signing.sh` in an authenticated Azure
Cloud Shell using Bash. It checks for the existing signing profile before
creating anything and prints the public client ID needed below. It selects the
existing signing subscription and verifies its tenant. No signing key or client
secret is exported.

Configure variables on `windows-signing`:

| Variable | Value |
| --- | --- |
| `AZURE_CLIENT_ID` | Client ID of `github-rdgen-signing` |
| `AZURE_TENANT_ID` | Same tenant as the working XCP-ng signing flow |
| `AZURE_SUBSCRIPTION_ID` | Same subscription as that signing flow |
| `WINDOWS_SIGNING_ENDPOINT` | `https://eus.codesigning.azure.net` |
| `WINDOWS_SIGNING_ACCOUNT` | `qutzlsigning` |
| `WINDOWS_SIGNING_PROFILE` | `qutzl-public` |
| `WINDOWS_SIGNING_ENABLED` | `true`, after federation and role assignment |

Before building a client, dispatch `generator-windows.yml` with
`signing_check_only=true` (leave version and ZIP URL empty), or run
`verify-windows-signing.yml` once it is on the default branch. The check signs a
small test DLL and checks Windows trust, the timestamp, and the `Qutzl LLC`
publisher. It does not compile or distribute RustDesk. Keep `WINDOWS_SIGNING_ENABLED=false` until the
identity, federation, and role assignment are configured. If validating a setup
branch before merge, temporarily allow only that exact branch in the GitHub
environment's deployment policies, run the signing-only check, and remove that
exception when the check finishes. Normal client signing still requires `master`.

There is no unsigned fallback. Separate Windows signing jobs sign and verify
the inner application EXE/DLL files, then packaging consumes those signed
files. A second isolated signing job signs the final EXE/MSI. Every verified
file must have a valid timestamp and a `Qutzl LLC` publisher signature.
The build and packaging jobs cannot request Azure signing tokens.

## Configure Apple signing and notarization

Create a `macos-signing` GitHub environment restricted to `master`. Export only
the Developer ID Application certificate and its private key as a
password-protected `.p12`. A development certificate or Developer ID Installer
certificate is not a substitute for this app-signing identity.

Set the environment variable `MACOS_SIGNING_IDENTITY` to the exact identity,
for example `Developer ID Application: <publisher> (<TEAMID>)`.
Set these environment secrets through GitHub settings or a private credential
card, never through chat or a committed configuration:

| Secret | Value |
| --- | --- |
| `MACOS_P12_BASE64` | Single-line base64 of the exported `.p12` |
| `MACOS_P12_PASSWORD` | The export password |
| `APPLE_API_KEY_ID` | App Store Connect notarization API key ID |
| `APPLE_API_ISSUER` | Issuer ID for that API key |
| `APPLE_API_PRIVATE_KEY_BASE64` | Single-line base64 of the `.p8` private key |

For an individual API key, omit `APPLE_API_ISSUER`. If your existing notarization
setup uses an Apple ID instead, leave the API-key fields empty and configure
`APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD`, and `APPLE_TEAM_ID` in this environment.
Use an app-specific password, never your normal Apple account password.

Signing runs separately from compilation on the matching Intel/Apple Silicon
runner. It imports the identity into a temporary keychain, signs nested code
and the app with hardened runtime and timestamps, notarizes and staples the
app, and checks Gatekeeper. It then creates, signs, notarizes, staples, and
validates the DMG. Rejected notarization stops delivery. The temporary
certificate, keychain, and API key are removed when the signer exits.

## Publish downloads

After validating the first signed builds, set the repository variable
`PUBLISH_PUBLIC_DOWNLOADS=true` to publish subsequent successful builds as
public GitHub Releases. Leaving it unset returns signed files only to the
private builder. This allows initial validation before publishing downloads.

Each release includes EXE/MSI or DMG files, SHA-256 checksums, and patched source
archives recording the RustDesk and RDGen source revisions. Source licensing
remains RustDesk's licensing; retain its notices when distributing your builds.
The source and native signatures can be reviewed independently of this private
builder. No signing keys or builder credentials are published.

Verify a Windows file with `Get-AuthenticodeSignature`; its status must be
`Valid` and publisher `Qutzl LLC`. On macOS, use `codesign --verify --deep --strict`,
`xcrun stapler validate`, and `spctl --assess` against the distributed app/DMG.
Test a real support session on a clean machine: no outgoing UI, no password
entry path, no automatic session acceptance, and a visible click-approval prompt.

Linux, Android, Windows x86, and the old self-hosted-runner flows remain legacy
workflows and are excluded from this public-support deployment. Linux signing
is deferred. The new flow requires an explicit release version, not `master`.

## Security review and limits

The previous configuration had unauthenticated build and upload routes, disabled
CSRF checks, permissive host handling, public port binding, a nonpersistent
database, writable client-policy sidecars, moving upstream patch scripts, and
signing steps that continued after failure. This flow addresses those paths.
Build actions and customization patches are pinned to reviewed revisions;
official upstream binary dependencies still need review with each release.

On RustDesk Server OSS, a private technician binary is not an authorization
credential. Someone can configure another RustDesk client for a publicly
reachable server. The recipient's click approval remains the access boundary;
the incoming-only role does not authenticate the requesting technician.
Native signing identifies the publisher and detects modification; it is not
a guarantee that antivirus will allow every build or that all dependencies
are vulnerability-free.

The reported block of `rdgen.crayoneater.org` has not been attributed to a
specific detection or independently cleared. This setup does not use that
service to build or sign clients. Preserve the exact Malwarebytes detection
category and affected file hash if a local build is flagged, then investigate
or submit a false-positive report rather than disabling protection.

Reference documentation:

- [RustDesk attended access](https://github.com/rustdesk/rustdesk/wiki/FAQ)
- [RustDesk advanced settings](https://rustdesk.com/docs/en/self-host/client-configuration/advanced-settings/)
- [RustDesk server access control](https://rustdesk.com/docs/en/self-host/rustdesk-server-pro/permissions/)
- [Azure Artifact Signing action](https://github.com/Azure/artifact-signing-action)
- [Azure workload federation](https://learn.microsoft.com/en-us/azure/developer/github/connect-from-azure-openid-connect)
- [Apple notarization](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution)
