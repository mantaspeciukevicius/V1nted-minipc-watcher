# Mini PC and FPV Watcher

Personal Vinted.lt and Skelbiu.lt mini PC, Skyzone goggles, and FPV whoop monitoring on LarkBox, with persistent history and Telegram reports.

**Documentation updated 3 December 2026.** The repository now includes the latest deployed source and tests, with safe configuration examples. See [DEPLOYMENT.md](DEPLOYMENT.md) for deployment boundaries and required local setup.

## Current behavior

- Checks every **30 minutes** in **Europe/Vilnius**; this installation uses items-only Telegram alerts (daily summaries are optional).
- Minimum **12 GB installed RAM**, approved CPU-specific asking-price ceilings and **20% negotiation allowance**.
- Frequent CPU searches plus rotating brand/model/generic terms, including NiPoGi.
- Up to **two visibly linked results pages** per query, within bounded source deadlines.
- New-candidate/drop notifications; unchanged listings and price increases do not send deal alerts.
- SQLite history, persistent Telegram outbox, safe backups, failure/recovery alerts and diagnostic retention.
- Explicit unknown availability/delivery/costs; no automatic login or purchase.

Detailed behavior, limitations and architecture: [PROJECT.md](PROJECT.md). Access and browser operations: [BROWSER.md](BROWSER.md). CPU evidence: [CPU_RESEARCH.md](CPU_RESEARCH.md).

## Operating the existing installation

Commands below run on the LarkBox. Installation: `/opt/containers/vinted-minipc-watcher`; container: `vinted-minipc-watcher`.

```bash
# Health/status and next scheduled check
docker exec vinted-minipc-watcher python /app/monitor.py status
# Immediate real check (updates history and may notify)
docker exec vinted-minipc-watcher python /app/monitor.py check
# Restrict manual check to one source
docker exec vinted-minipc-watcher python /app/monitor.py check --source skelbiu
# Recent logs / follow logs
docker logs --tail 100 vinted-minipc-watcher
docker logs --follow --tail 100 vinted-minipc-watcher
# Matches, recent reports and above-target watchlist
docker exec vinted-minipc-watcher python /app/monitor.py matches
docker exec vinted-minipc-watcher python /app/monitor.py reports
docker exec vinted-minipc-watcher python /app/monitor.py watchlist
# Replace ID with an actual stored identity
docker exec vinted-minipc-watcher python /app/monitor.py history --id 'skelbiu:88410680'
# Preview the daily summary without sending it
docker exec vinted-minipc-watcher python /app/monitor.py preview-daily
# Explicitly retry retained pending Telegram reports
docker exec vinted-minipc-watcher python /app/monitor.py retry
# Pause/resume monitoring; manual checks remain explicit actions
docker exec vinted-minipc-watcher python /app/monitor.py disable
docker exec vinted-minipc-watcher python /app/monitor.py enable
# Restart only this container
docker restart vinted-minipc-watcher
```

Manual checks do not move recurring slots. Docker resumes the service after reboot when Docker starts, unless deliberately stopped.

## Settings

Secrets stay in the live `.env` file (never commit it). Read-only configuration is mounted from `config/`. Preserve existing settings when updating.

| Setting | Deployed value/purpose |
| --- | --- |
| `TIMEZONE` | `Europe/Vilnius` |
| `SCHEDULE` | `half_hourly` |
| `NOTIFY_MODE` | `deals_and_daily` |
| `DAILY_REPORT_TIME` | `19:00` |
| `MIN_RAM_GB` | `12` |
| `NEGOTIATION_MARGIN_PERCENT` | `20` |
| `MAX_ASKING_PRICE_EUR` | Default absolute cap `175` |
| `BUYER_MARKET` | `LT` |
| `ALLOWED_SELLER_COUNTRIES` | `LT,PL,FI,LV,EE` |
| `EVIDENCE_RETENTION_DAYS` | `30` |
| `EVIDENCE_MAX_MB` | `512`, soft diagnostic size target |
| `RETENTION_DAYS` | Backup retention; price history is not pruned |
| `ENABLE_TELEGRAM` | Enabled with locally configured token/chat |

CPU ceilings and approval: `config/cpu-policy.json`. Browser query/budget/pagination bounds: `config/browser.json`, `config/skelbiu.json`. Bounded retry/incident thresholds: `config/recovery.json`. The deployed watcher uses local Chromium/Playwright and manual imports. Brave remains unconfigured. The watcher has no Firecrawl integration. Access authorization is a private local record; do not publish it.

After `.env` changes:

```bash
cd /opt/containers/vinted-minipc-watcher
docker compose up -d --force-recreate watcher
```

## Manual checkout verification

Public-page shipping prices do not prove delivery to your Lithuanian address. The browser records explicit displayed buyer fees and shipping starting prices where available. Starting prices remain lower bounds, with the delivered estimate incomplete.

Export an editable template for a real stored listing:

```bash
cd /opt/containers/vinted-minipc-watcher
docker exec vinted-minipc-watcher python /app/monitor.py verification-template --id 'vinted:LISTING_ID' > data/verification.json
nano data/verification.json
```

Manually open the listing and checkout for the actual destination. Recheck hardware, current asking price and availability too. Fill `observed_at` with the actual review time and UTC offset, `evidence_source` with a clear source note, and `details_confirmed: true` only after checking the supplied hardware details. Availability and delivery need their own explicit evidence. Use `DIRECT_LT_CONFIRMED` only if checkout offers the Lithuanian destination.

Each known cost requires `amount`, `currency`, `status` (`confirmed` or `estimated`), `source` and `timestamp`. Unknowns stay null/UNKNOWN. Zero additional charges require evidence too. A forwarding route needs explicit feasibility plus separate forwarding/local delivery components. Do not treat a checkout-only review as fresh hardware verification.

Import the reviewed file:

```bash
cp data/verification.json data/inbox/checkout-verification.json
docker exec vinted-minipc-watcher python /app/monitor.py check
```

## Tests

GitHub Actions runs the unit suite and validates Compose on pushes to main and pull requests. The tests use fixtures and mocks for marketplace and Telegram calls. Run with strict-target defaults for the historical policy regressions; dedicated tests separately exercise the 20% negotiation setting:

```bash
docker exec -e NEGOTIATION_MARGIN_PERCENT=0 vinted-minipc-watcher python -m unittest discover -s /tests -q
```

A manual check reports a busy watcher if a scheduled or manual scan already holds the execution lock. Retry after that scan finishes.

An isolated smoke run uses a temporary database with external sources and Telegram disabled; it is not a live search:

```bash
docker exec vinted-minipc-watcher python /app/monitor.py check --dry-run
```

## Backups and diagnostic cleanup

```bash
docker exec vinted-minipc-watcher python /app/monitor.py backup
docker exec vinted-minipc-watcher python /app/monitor.py cleanup
```

Backups are in `backups/`; copy them off-device. Cleanup removes eligible old timestamped browser-evidence directories, while preserving two recent days and active incidents. Its size target can be exceeded by protected evidence. It does not prune SQLite history, backups or manual imports.

Restore a selected backup with monitoring stopped, preserving the current database first:

```bash
cd /opt/containers/vinted-minipc-watcher
docker compose stop watcher
mkdir -p data/pre-restore-$(date +%Y%m%dT%H%M%S)
# Move watcher.sqlite plus any -wal/-shm files into the new directory.
# Copy the selected known-good backup to data/watcher.sqlite.
# Keep ownership accessible to container UID 1000, then:
docker compose up -d watcher
docker exec vinted-minipc-watcher python /app/monitor.py status
```

## Updates and removal

Back up first. Review the selected code revision, tests and configuration before rebuilding. The live directory is not a Git checkout: `git pull` there is not an update procedure. Do not replace the live `.env`, private authorization, persistent data or backups with repository examples. Consult [DEPLOYMENT.md](DEPLOYMENT.md) for snapshot differences.

```bash
cd /opt/containers/vinted-minipc-watcher
docker compose build watcher
docker compose up -d watcher
```

Stop/remove only this Compose project with `docker compose down` from that directory. Data/backups remain until deliberately archived or removed. Do not use global Docker cleanup commands or alter unrelated services.

## Limits and privacy

No full-catalogue coverage, automatic purchase, authenticated checkout, guaranteed relist deduplication or live shipping guarantee is claimed. Source errors are not zero stock. Listing IDs are stable within each marketplace, while new IDs on relisted products may create new candidates. Seller claims may be incorrect. Telegram retries reduce duplicates but cannot guarantee exactly-once delivery.

Repository content excludes `.env`, credentials, private authorization, databases, imports, browser captures and logs. Historical reports are dated records, not current status. Previously reviewed Vinted/ECB/PirkEU sources are references, not a fresh certification of current terms or tariffs.


### Items-only Telegram notifications

Set `NOTIFY_MODE=deals_only` in the local `.env` and recreate the existing
container to receive qualifying item/price/availability events without daily
summaries or source incident/recovery messages. Source failures, recovery state
and per-check reports remain recorded locally. The 30-minute search schedule,
price/RAM policies and outbox delivery receipts are unchanged. Daily previews
remain available on demand; status reports no scheduled daily summary in this mode.


### Skyzone FPV goggles (16 December 2026)

The same watcher monitors mini PCs, Skyzone FPV goggles, and FPV whoops.
Both Vinted.lt and Skelbiu.lt receive one `skyzone` search per existing 30-minute
run, before CPU discovery. The CPU frequent searches and rotating terms remain,
and the same browser session, source deadlines and detail limits are used.

`config/skyzone.json` enables the category. `models: []` means all Skyzone models;
`max_asking_eur: null` means **no goggles price ceiling**. Optional model ceilings
can be set in `model_max_asking_eur`, using canonical names such as `SKY04X PRO`.
An optional nonempty `models` list restricts exact canonical model names.
The mini-PC 12 GB requirement, CPU prices and EUR175 hard limit never apply to
goggles. A no-ceiling notification is a discovery alert, not a value assessment.
Prices, current availability, condition and delivered costs remain evidence-based.

Model aliases include SKY-numbered goggles (including SKY02, SKY03 and SKY04), Pro spellings and Skyzone-branded
Cobra variants. A genuine Skyzone goggles title with an unidentified model remains
unverified and can alert in all-models mode. Accessories-only offers, explicit
broken/parts listings and unrelated brands are excluded by default. Conflicting
model claims require manual review; the parser does not choose a more attractive
model or invent included accessories. Bundles with accessories can qualify.

Rows now include a JSON `product_type` (`mini_pc` or `fpv_goggles`), with
`goggles_model` and brand fields for goggles. Existing rows without a category
remain mini PCs. Marketplace IDs, history, price-change detection, deduplication
and the persistent Telegram outbox remain shared. No new database/schema migration,
scheduler or credentials are required.

Goggles alerts use a SKYZONE FPV WATCHER heading, actual asking price, model,
condition, evidence age, availability, delivery and verification gaps. They do not
ask for RAM, CPU or PC idle-power evidence. Refreshed ads and repeated search terms
do not generate duplicate new-item alerts. Card refreshes do not renew detail
evidence or revive sold items. Daily and routine health notifications stay off
when `NOTIFY_MODE=deals_only`; qualifying PC and goggles events still send.

```bash
docker exec vinted-minipc-watcher python /app/monitor.py goggles
docker exec vinted-minipc-watcher python /app/monitor.py goggles --source skelbiu
```

The regular `matches` command lists both categories, with JSON category labels.
Set `enabled` false to stop goggles searches and eligibility without changing the
mini-PC configuration. Tests for goggles are synthetic and never send real alerts.


### Compact Telegram results

Each found-item alert uses four content lines: listing name, asking price,
marketplace/event/availability, and direct link. A blank line separates items.
This applies to both mini PCs and Skyzone goggles. Verbose specification, fee,
evidence and source diagnostics remain in local reports, not the item message.
Unknown availability is labelled; an asking price is not a delivered total.

The private Telegram chat has a **Menu** button with `/matches`, `/pcs`,
`/goggles`, `/status`, `/check`, and `/help`. Use `/check` to scan both marketplaces immediately without shifting the schedule. Listing commands show up to five recent
matches in the four-line format, from the stored evidence. Only commands from
the configured private chat receive replies. The menu does not trigger searches
or change scheduled alerts. It requires a dedicated watcher bot with no webhook.

Use the Telegram **Menu → Tracking** to list enabled categories and extra searches.
`/add DJI RC-2` adds a title phrase on both marketplaces; `/remove DJI RC-2`
stops tracking it without deleting history. Up to two extra phrases can run per
check, within the existing time budgets. Phrase alerts are suggestions: inspect
the title, price, condition and accessories yourself. Existing PC and Skyzone
listings keep their category rules. Use `/settings pcs off` or
`/settings skyzone off` to pause a category (use `on` to resume).
`/settings skyzone_max 300` caps Skyzone asking prices in euros; use
`/settings skyzone_max default` to fall back to the file policy.
Changes persist in SQLite and take effect on the next check.

### FPV whoops

Vinted.lt and Skelbiu.lt search for Air65, Mobula6, and Mobula7 on each check.
One additional model rotates each half-hour slot from Air75, Meteor65, Meteor75,
Meteor85, Mobula8, Mobeetle6, Meteor65 Pro, and Meteor75 Pro. Air65 and the rotating term get one results
page per source within the existing time budget. Model matching also accepts
spaced titles and variants such as Meteor75 Pro. Standalone cases, frames, propellers, chargers and other parts are excluded,
along with explicitly defective drones and Air75 keyboards. The filter recognizes
common Lithuanian and Polish accessory terms. Drone bundles can still qualify.

Use `/settings whoops off` to pause this watch and `/settings whoops on` to resume.
The existing `/settings mobula` command controls the same watch.
