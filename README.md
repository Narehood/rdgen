# Qutzl Support ? modified RDGen fork

This is a Qutzl-specific fork of [RDGen](https://github.com/bryangerlach/rdgen),
maintained for Qutzl Support. Its presets, branding, and signing workflows are
configured for Qutzl. **The included build automation will not work unchanged
for other users or organizations.** It requires maintainer-controlled repository
settings and signing credentials; cloning or forking the repository does not
provide those credentials.

This repository does not provide a public generator service.

## Client variants

- **CLIENT:** public support client, incoming connections only. Every session
  requires the person at the client to click Accept. Password access is disabled.
- **Technician:** maintainer-only client. Its build artifacts remain encrypted
  during transfer and are kept out of public downloads.
- Both variants use the current blue Qutzl logo for the application icon and
  in-app branding. Built-in automatic updates are disabled; releases are
  distributed as newly signed downloads.

## Builds and distribution

The maintained build targets are Windows x64, macOS on Intel and Apple Silicon,
and Linux x64. Linux is CLIENT-only and includes DEB, RPM and AppImage packages.
Builds use the checked-in presets and an explicit upstream RustDesk release.
The client configuration is compiled into the application before signing.

Windows application files and final installers are signed and verified for a
trusted Qutzl LLC publisher and timestamp. macOS builds require Developer ID
signing, notarization, stapling, and Gatekeeper validation. There is no unsigned
fallback in these flows.

Only CLIENT releases may be published publicly. Technician releases are for the
maintainer's local use. See the [maintainer build guide](docs/private-signed-builder.md)
for the required repository settings and build procedure. Linux packages include
checksums; native Linux package signing is not configured.

## Upstream and licensing

This is a modified fork, not an official RustDesk or upstream RDGen release.
RDGen and RustDesk retain their respective upstream licenses and notices.
Corresponding patched client source accompanies public binary releases.
