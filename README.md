# Mini PC Watcher

Mini PC Watcher is a self-hosted price tracker for **Vinted.lt** and **Skelbiu.lt**. It finds compact PCs that match your hardware and price criteria, records listing and price history in SQLite, and sends Telegram alerts for new candidates and price drops. It runs on a Docker host such as a low-power home server.

## What it tracks

- **Listings and prices.** Chromium and Playwright check public search pages using frequent CPU queries and rotating brand and model terms. Each query follows up to two linked pages within a source time budget.
- **Buying criteria.** The default minimum is 12 GB of installed RAM. CPU-specific price targets and a negotiation margin let close offers surface with a separate label.
- **Telegram alerts.** The default schedule checks every 30 minutes and sends a daily summary at 19:00, Europe/Vilnius time. Unchanged listings stay quiet. A persistent outbox tracks delivery and supports retries.
- **Evidence and history.** SQLite stores observations, price changes, availability, and source health. The watcher takes regular backups and ages out eligible browser diagnostics. JSON, CSV, and Vinted text leads can also be imported through `data/inbox/`.

For example, the default N150 asking-price target is **€130**. The 20% margin allows negotiation alerts up to **€156**. Fees and delivery are assessed separately and remain unknown until there is evidence. [CPU policy](config/cpu-policy.json)

## Quick start

You’ll need Docker with the Compose plugin and a host that can run the Chromium image.

```bash
git clone https://github.com/mantaspeciukevicius/V1nted-minipc-watcher.git
cd V1nted-minipc-watcher
cp .env.example .env
chmod 600 .env
mkdir -p data/inbox backups
docker compose config --quiet
docker compose up -d --build watcher
docker compose exec watcher python monitor.py check --dry-run
```

The `data/` and `backups/` directories need to be writable by the container user, UID 1000. The dry run uses a temporary database with marketplace access and Telegram disabled.

The example configuration starts with browser checks and Telegram disabled. Before enabling live checks, record your authorization in the private `config/direct-authorization.json` using the example template, then set `ENABLE_AUTHORIZED_DIRECT_CHECKS=true` in `.env`. Browser checks pause when a marketplace restricts access. [Authorization template](config/direct-authorization.example.json) · [Browser operation](BROWSER.md)

For Telegram, add your bot token and chat ID to the private `.env` and set `ENABLE_TELEGRAM=true`. Recreate the service to load the updated `.env` and check its status.

```bash
docker compose up -d --force-recreate watcher
docker compose exec watcher python monitor.py status
```

## Configuration

| Setting | Default or purpose |
| --- | --- |
| `SCHEDULE`, `TIMEZONE` | `half_hourly`, `Europe/Vilnius` |
| `NOTIFY_MODE`, `DAILY_REPORT_TIME` | `deals_and_daily`, `19:00` |
| `MIN_RAM_GB` | `12` GB installed |
| `NEGOTIATION_MARGIN_PERCENT` | `20` above the CPU-specific asking-price target |
| `MAX_ASKING_PRICE_EUR` | `175` absolute asking-price cap |
| `BUYER_MARKET`, `ALLOWED_SELLER_COUNTRIES` | `LT` buyer market, eligible seller scope `LT,PL,FI,LV,EE` |
| `EVIDENCE_RETENTION_DAYS`, `EVIDENCE_MAX_MB` | `30` days and a soft `512` MiB target for browser diagnostics |
| `RETENTION_DAYS` | Backup retention period |

CPU approval and asking-price targets live in `config/cpu-policy.json`. Query lists, page limits, and source budgets live in `config/browser.json` and `config/skelbiu.json`. Recovery thresholds live in `config/recovery.json`. Local browser discovery uses Chromium directly. The optional Brave adapter is disabled in the example, and Firecrawl is unnecessary.

## Operating the watcher

Run these from the Compose directory. The original LarkBox installation lives at `/opt/containers/vinted-minipc-watcher`.

| Task | Command |
| --- | --- |
| Show health, source status, and schedule | `docker compose exec watcher python monitor.py status` |
| Run a live check | `docker compose exec watcher python monitor.py check` |
| Check Skelbiu only | `docker compose exec watcher python monitor.py check --source skelbiu` |
| View matches, recent reports, or above-target listings | `docker compose exec watcher python monitor.py matches` (or `reports` / `watchlist`) |
| Inspect a listing’s price history | `docker compose exec watcher python monitor.py history --id 'vinted:LISTING_ID'` |
| Preview the daily summary | `docker compose exec watcher python monitor.py preview-daily` |
| Retry pending Telegram messages | `docker compose exec watcher python monitor.py retry` |
| Pause or resume scheduled checks | `docker compose exec watcher python monitor.py disable` (or `enable`) |
| Follow logs | `docker compose logs -f --tail 100 watcher` |

A live manual check updates history and may send an alert. If another scan is running, the command reports that the watcher is busy. The container starts again when Docker restarts unless it was deliberately stopped.

### Verify delivery and total cost

Use checkout for the actual destination before relying on a delivered price. The watcher can record displayed buyer fees and shipping starting prices. A starting price is a lower bound, and catalogue visibility alone leaves delivery unverified.

Replace `LISTING_ID` with the stored listing’s numeric ID when generating the template.

```bash
docker compose exec -T watcher python monitor.py verification-template --id 'vinted:LISTING_ID' > data/verification.json
```

Fill in the actual review time with its UTC offset. Record separate evidence for hardware, availability, and delivery. Set `details_confirmed` only after checking the hardware, and use `DIRECT_LT_CONFIRMED` when checkout offers the Lithuanian destination. Each known charge needs an amount, currency, source, timestamp, and status. Leave unknown amounts as `null`. For forwarding, include evidence for the route and separate forwarding and local delivery charges.

```bash
cp data/verification.json data/inbox/checkout-verification.json
docker compose exec watcher python monitor.py check
```

### Backups and updates

```bash
docker compose exec watcher python monitor.py backup
docker compose exec watcher python monitor.py cleanup
```

Backups are saved under `backups/`. Browser cleanup preserves recent evidence and evidence tied to active incidents. SQLite price history is retained independently.

Before an update, back up SQLite and keep the live `.env`, authorization record, data, and backups. To restore, stop the watcher, move the current SQLite database and any `-wal` or `-shm` files aside, and copy in a verified backup before starting it again. The original deployment uses a separate installation directory. [Deployment notes](DEPLOYMENT.md)

## Tests

GitHub Actions runs the offline regression tests and validates Compose on pushes to `main` and pull requests.

```bash
PYTHONPATH=app NEGOTIATION_MARGIN_PERCENT=0 python3 -m unittest discover -s tests -q
```

The command uses strict price targets for historical regressions. Dedicated tests exercise the negotiation margin. [GitHub Actions](https://github.com/mantaspeciukevicius/V1nted-minipc-watcher/actions)

## How to read the results

Discovery is bounded by the configured queries and page limits. Source failures are reported separately from empty search results. Relisted items can have new IDs. Treat seller claims, eligibility for delivery, and checkout totals as item-specific evidence. Telegram retries track confirmed deliveries, though a crash during delivery can still result in a duplicate message.

Credentials, authorization records, runtime databases, imports, and browser captures belong in the local deployment. [Project design](PROJECT.md) · [Browser operation](BROWSER.md) · [CPU research](CPU_RESEARCH.md)
