# Self-hosted signed client builds

Use [the private signed builder guide](docs/private-signed-builder.md) for the
NetBird-only Docker deployment, authenticated UI/API, Azure Windows signing,
and Apple Developer ID signing and notarization.

Public-support clients are incoming-only and require click approval. Password
access is disabled. The supported signed targets are Windows x64 and macOS
Intel/Apple Silicon; Linux signing is deferred.

The public generator at rdgen.crayoneater.org and the old USB-token signing API
are not used by this deployment.
