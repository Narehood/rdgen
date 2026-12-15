# Maintainer build and signing guide

This fork is configured for Qutzl Support. The included workflows are restricted
to the maintainer repository and `master` branch. A clone or fork will not build
signed clients unchanged. Signing credentials and publication credentials are
maintainer-controlled settings; never commit them.

## Presets and branding

`branding/public-support.json` defines CLIENT. It accepts incoming connections
only and requires click approval for every session. Passwords, unattended access,
hidden connection management, and built-in automatic updates are disabled.

`branding/technician.json` defines the private technician variant. It can initiate
connections and uses the same attended-only policy for any incoming session.
Both variants use `branding/qutzl-support.png` for the icon and in-app logo.
Embedded images from old exported presets are ignored.

The embedded application identifier matches the executable and service name:
`QutzlSupport` on Windows/macOS and `qutzlsupport` on Linux. RustDesk installers
reject spaces in that identifier. Windows file descriptions and product labels
use the friendly `Qutzl Support` name separately. Custom Windows installs ignore
the stock RustDesk legacy registration.

The preset direction and attended-access settings are applied after advanced
options. The approved server and public key are checked before compiling.
Client policy is compiled into the signed executable; writable custom sidecar
files cannot replace it. This is a client build policy, not an authorization
mechanism on the remote support server. Session approval remains necessary.

## Repository settings

Set these repository secrets:

| Secret | Purpose |
| --- | --- |
| `ZIP_PASSWORD` | Encrypt generated configuration archives |
| `PRIVATE_ARTIFACT_PASSWORD` | AES-256 encryption for technician build artifacts; use at least 32 random characters |

Set repository variables `RUSTDESK_SERVER` and `RUSTDESK_PUBLIC_KEY` to the
approved server hostname and its public Ed25519 key. The public key is not a
private signing credential.

Create protected environments named `windows-signing` and `macos-signing`, each
allowing deployments only from `master`. Native signing happens in those jobs;
compilation jobs receive no native signing credentials.

## Windows signing

Create a dedicated managed identity and an exact federated credential for the
repository's `windows-signing` environment. Use issuer
`https://token.actions.githubusercontent.com` and audience
`api://AzureADTokenExchange`. Immutable GitHub subjects include the owner and
repository IDs; use the subject from this repository's OIDC settings.

Grant the identity Artifact Signing Certificate Profile Signer. A profile-scoped
role is the narrowest option. The portal's signing-account IAM workflow grants
this role across profiles in that account. No client secret or exported signing
key is needed.

Configure these variables on `windows-signing`:

| Variable | Value |
| --- | --- |
| `AZURE_CLIENT_ID` | Dedicated identity's Client ID |
| `AZURE_TENANT_ID` | Signing tenant |
| `AZURE_SUBSCRIPTION_ID` | Signing subscription |
| `WINDOWS_SIGNING_ENDPOINT` | Signing endpoint |
| `WINDOWS_SIGNING_ACCOUNT` | Signing account name |
| `WINDOWS_SIGNING_PROFILE` | Certificate profile name |
| `WINDOWS_SIGNING_ENABLED` | `true` once identity, federation and role assignment are ready |

Before building a client, dispatch the Windows generator with
`signing_check_only=true`. It signs a small test DLL and verifies Windows trust,
the `Qutzl LLC` publisher, and an RFC 3161 timestamp. All client build jobs are
skipped. If checking a setup branch before merge, temporarily allow only that
exact branch in the environment policy, then remove the exception when finished.
Normal client signing uses `master`. Pre-release validation builds may also run
from the reviewed setup branch when their exact commit is listed in
`BUILD_VALIDATION_COMMITS` and that branch is temporarily allowed in the signing
environment. The original private Windows test also supports its dedicated
commit pin. Remove validation pins and temporary branch policies when finished.

Application EXE/DLL files are signed first. Packaging consumes the signed
payload, then a second signing job signs and verifies final EXE/MSI installers.
There is no unsigned fallback.

After final signing, separate Windows runners install the EXE and MSI, verify
the installed files and service, repeat installation or repair, then uninstall.
The EXE check also verifies that unrelated legacy RustDesk files and registration
remain intact. Signing credentials are absent from those acceptance jobs.
Installed-file checks also verify RustDesk's copied Windows RuntimeBroker
against the trusted system binary by signature and SHA-256. Release artifacts
continue to require the Qutzl publisher and a signing timestamp for every binary.

## macOS signing and notarization

Use a Developer ID Application certificate with its matching private key. An iOS
distribution or development certificate cannot replace it.

On `macos-signing`, set variable `MACOS_SIGNING_IDENTITY` to the certificate's
exact identity and secrets `MACOS_P12_BASE64` and `MACOS_P12_PASSWORD` for the
encrypted certificate bundle.

For notarization, set secrets `APPLE_API_KEY_ID`, `APPLE_API_PRIVATE_KEY_BASE64`,
and, for an organization account, `APPLE_API_ISSUER`. Alternatively use `APPLE_ID`,
`APPLE_APP_SPECIFIC_PASSWORD`, and `APPLE_TEAM_ID`.

The signing job uses an ephemeral keychain and hardened runtime. It signs nested
native code, notarizes and staples the app, then signs, notarizes and staples the
DMG. Signature, notarization, stapling or Gatekeeper failures block delivery.

## Run a build

In GitHub Actions, select the Windows, macOS or Linux generator, choose **Run workflow**
on `master`, select `public-support` or `technician` (Linux is CLIENT-only), and enter an explicit
RustDesk release version. An optional application version changes the embedded
version without selecting a different upstream release. Windows
`signing_check_only` must be false for an actual client build.

The preparation job reads the checked-in preset and blue branding directly.
It does not require a hosted generator. The upstream release is resolved to a
commit and reused by subsequent build jobs. Corresponding patched source and
source revisions are retained alongside the generated artifacts.

Windows packaging and Mac signing can reuse retained build artifacts with
`resume_from_run` and `resume_build_commit`. The workflows verify the exact
repository, preset, version and successful compilation before reuse. Windows
also requires a successfully signed payload. When collecting such a run, pass
`--expected-build-commit` for the original source commit; the manifest records
both that revision and the workflow revision used for the retry.
Windows acceptance checks can also reuse final signed installers with
`validate_from_run` and `validate_build_commit`; this verifies both signing
stages before running fresh installation tests without recompilation.

Technician payloads, packaging source, installers and final downloads are
encrypted before CI artifact uploads. Caches are disabled for technician builds.
Keep the artifact password locally to collect those files. Public CLIENT
artifacts may be downloaded without that encryption password.

## Distribution policy

Save CLIENT and technician downloads in separate local folders. Publish only
verified CLIENT downloads, their checksums and corresponding patched source.
Windows and macOS require the native signing checks above. Linux package signing
is not configured; Linux releases include checksums and verified source provenance.
Technician files must never be included in public releases or public storage.
Built-in automatic updates are disabled; distribute a new signed download for
subsequent releases.

Use `scripts/collect_builds.py --run RUN_ID --profile PRESET --platform PLATFORM`
to collect a successful run. It verifies the repository, branch, workflow,
preset, checksums and source revision metadata. Windows files also undergo a
local Authenticode check when collected on Windows. Downloads go into separate
Technician/Public, version, platform and run folders under the user's Downloads directory.
The technician decryption key may be supplied through the environment or the
maintainer's local credential store. For an authorized setup-branch validation
build, collection additionally requires `--expected-preview-commit` with the exact
reviewed commit. Public publication always requires a successful CLIENT run from
`master`.

`scripts/publish_client.py DOWNLOAD_FOLDER` validates a collected CLIENT folder
and previews publication. Add `--site-aliases` to include the fixed filenames
expected by the download page, then `--upload` to publish the validated plan.
Its destination configuration stays in the maintainer's local credential store,
outside this repository. Wrangler uses its existing OAuth login or an API token
supplied through the environment. Technician manifests are rejected before any
network access.

Versioned binaries, checksums and source are uploaded before the stable site
aliases. Alias checksums name the actual public download file; signed binary
bytes remain unchanged. Stable objects store revalidation cache metadata, while
versioned objects store immutable metadata. Publication checks the public length and ETag against the
uploaded bytes, requesting identity encoding so compressed checksum responses
cannot weaken or invalidate the check.

The site names are Windows `qutzlsupport-win64.exe`/`.msi`, macOS
`qutzlsupport-macos-aarch64.dmg` and `qutzlsupport-macos-x86_64.dmg`, and Linux
`qutzlsupport-linux-x86_64.deb`/`.rpm`/`.AppImage` plus
`qutzlsupport-linux-suse-x86_64.rpm`. Corresponding source uses
`qutzlsupport-source-PLATFORM.tar.gz`, with the architecture in Mac/Linux names.
The alias plan requires every package and source archive advertised for that
platform. Unsupported Android, Arch and Linux ARM downloads remain unavailable.

For example, preview a collected CLIENT release with:

```sh
python scripts/publish_client.py DOWNLOAD_FOLDER --site-aliases
```

Review the plan and add `--upload` to publish. Publishing is a separate,
maintainer-triggered operation; merging this repository never uploads a client.

## Current delivery scope

CLIENT 1.5.5 is published for Windows, macOS Intel/Apple Silicon and Linux x64.
The Windows technician EXE/MSI also passed native installation acceptance and
remains private. Technician macOS delivery is deferred after hosted Apple Silicon
runner allocation cancellations. Its retry and collector are stopped; no native
build failure is being waived for a delivered artifact. Temporary setup-branch
signing policies and commit pins have been removed. Resume technician Mac builds
only when requested; it does not block merging the completed builder setup.

## Validation

Run the Python test suite, workflow lint, script syntax checks and dependency
audit before publishing changes. Native builds require platform signing checks
in addition to configuration tests. The Windows signing-only probe validates the
credential flow; it does not validate a RustDesk binary or guarantee antivirus
acceptance.

Upstream RDGen and RustDesk licenses and notices continue to apply. Include
corresponding patched client source with public binary releases.
