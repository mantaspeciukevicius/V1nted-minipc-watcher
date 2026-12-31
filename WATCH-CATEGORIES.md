# Product watch categories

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

### Single-cell FPV batteries

Add the `1s lipo` watch to enable searches for 1S packs at selected capacities from
300 to 580 mAh. Generic, brand-only and supported parts-bundle titles can be
opened for detail checks. The matches require cell-count and capacity evidence.
Known faulty battery bundles are excluded. Check plugs, pack dimensions and
condition before buying.

Removing the watch pauses its searches and alerts while preserving history.
Re-add it to resume.
