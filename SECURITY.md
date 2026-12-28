# Security policy

If an executor starts without authorization, reads another chat’s data, escapes its workspace or exposes credentials, [report it privately on GitHub](https://github.com/thitcc/hermes-orchestrator/security/advisories/new). Do not post exploit details in a public issue or pull request.

Include the plugin version or commit, Hermes version, operating system, client and whether the backend is local or remote. Describe what you authorized, what happened instead and which data or action was affected. For routing issues, include the provider type and model name, not the endpoint or account details.

Use a disposable workspace and synthetic files for reproduction. Do not attach credentials, session identifiers, transcripts, configuration files or raw logs. If a credential was exposed, revoke or rotate it immediately rather than waiting for a response.

For ordinary bugs with no security impact, use [Issues](https://github.com/thitcc/hermes-orchestrator/issues).
