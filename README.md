# RDGen private RustDesk builder

Build public attended-support clients with a private generator behind NetBird.

- Windows x64: Azure Artifact Signing for application files, EXE, and MSI.
- macOS Intel and Apple Silicon: Developer ID signing, notarization, and stapled DMGs.
- Incoming connections only, click to accept every session, password access disabled.
- Client policy compiled into the application before signing.
- Authenticated UI/API, separate runner credentials, and persistent Docker storage.
- Optional public GitHub downloads with checksums and corresponding patched source.

Read the [deployment and signing guide](docs/private-signed-builder.md) to configure
the Docker host, NetBird transfers, Azure identity, and Apple credentials before use.
Linux signing is deferred; the public-support flow currently enables Windows/macOS.

This fork is based on [bryangerlach/rdgen](https://github.com/bryangerlach/rdgen).
RustDesk client sources retain their upstream licensing and notices.
