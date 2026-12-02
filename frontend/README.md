# InfraPulse Obsidian

React/TypeScript web client for the InfraPulse API. The inventory canvas is an illustrative view, not a physical network map.

## Development

From this directory run `npm ci`, `npm run build`, and `npm test` (local Google Chrome required; CI uses Playwright Chromium). Vite binds to loopback and proxies API requests to 127.0.0.1:18000. For the existing local Kind lab, run the documented kubectl port-forward in a separate terminal before `npm run dev`.

## Local Docker lab

From repository root, with the documented local backend configuration, use:

```sh
docker compose -f compose.yml -f compose.frontend.yml up -d --build frontend
```

Open http://127.0.0.1:8080. This starts dependencies if needed; do not run it against an unrelated or production deployment. The UI container uses a pinned unprivileged Nginx image, same-origin API proxy, read-only filesystem and a loopback host port. No API credentials are baked into the image. An API key entered in Settings stays in memory until reload. Use trusted-operator lab only; TLS and multi-user authorization are not provided.

Tests intercept API calls and do not probe real networks. Frontend container health checks only Nginx; backend readiness is checked separately.

## Registry delivery

Main-branch CI publishes the exact tested frontend image to ghcr.io/luciddie/infrapulse-frontend using a commit-SHA tag and build provenance. Use the verified digest from CI or release notes. The local Compose example builds from source; the Helm image reference can use the registry digest. Registry access may require authentication if the package is private.

## Kubernetes lab

The Helm chart defaults to frontend.enabled=false. When enabled, set
frontend.image.reference to a trusted built image (prefer a verified digest).
For a local Kind lab, load the locally built image into the named cluster
before enabling the frontend. Review the rendered manifests and the current
release values before upgrading. The UI service is ClusterIP only; use a
loopback kubectl port-forward to service/infrapulse-frontend 8080:8080.
NetworkPolicy enforcement requires a supporting CNI. No public ingress or
TLS is configured by this chart.

Local validation: four Playwright tests, production build, isolated Docker
smoke tests, Helm lint with frontend disabled and enabled, Kubernetes server
dry run, temporary frontend rollout and live API proxy, and live browser
navigation. No actual scan was initiated during these tests.
