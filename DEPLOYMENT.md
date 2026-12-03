# Deployment and repository snapshots

Updated 3 December 2026.

The repository now includes the latest deployed application source, regression tests, Docker Compose/browser build, and safe configuration examples. This includes negotiation alerts, compact RAM/M.2 parsing, missing-item handling, quiet price-increase history, daily negotiation counts, two-page discovery, displayed fee evidence, checkout templates and diagnostic retention.

The live installation is `/opt/containers/vinted-minipc-watcher` and is not a Git checkout. Container: `vinted-minipc-watcher`. The separate Git checkout publishes to https://github.com/mantaspeciukevicius/V1nted-minipc-watcher . Source files were copied from that installation; the example environment was aligned with half-hourly Lithuanian-buyer monitoring while leaving credentials and direct access disabled.

The regression suite covers titleless Vinted cards, marketplace access pauses, detail recovery, indexed-search isolation, installed RAM and mixed CPU claims, fee evidence, and price alerts. Existing policy regressions use a zero negotiation margin. Dedicated negotiation tests exercise the configured 20% allowance.

Not published: live `.env` or editor copies, bot tokens/chat destination, API keys, private authorization, database, imports, logs, browser evidence or backups. `config/market-policy.json` is a public-source policy note, not a private authorization record.

A fresh installation needs its own local `.env`, writable data/inbox/backups directories for container UID 1000, and explicit access authorization before enabling browser sources. Never overwrite existing deployment settings or persistent state from repository examples. Review source access rules before enabling any adapter. See [README.md](README.md) and [BROWSER.md](BROWSER.md).

A restart while monitoring is disabled skips catch-up scans and missed summaries. If Brave Search is configured, its errors leave the marketplace adapters available, and indexed hits yield to browser or manual observations of the same listing.

Discovery now validates the final marketplace listing ID and gives negotiation candidates regular detail slots within the existing scan budget. Manual checkout evidence retains its own verification timestamp, and historic timestamps with offsets are compared as UTC instants. Automatic Telegram flushes send at most four parts per pass and retain confirmed parts. The explicit retry command can drain the available outbox. The GitHub workflow uses example settings and offline tests.
