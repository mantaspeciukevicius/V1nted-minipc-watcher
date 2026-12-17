"""Shared bounded detail planning and persistent watchlist cooldowns."""
import json
import tracking
import math
import os
from datetime import datetime, timezone, timedelta
from cpu_policy import assessment, parse, minimum_ram
from product_policy import assess, is_goggles, DEAL_STATES, WATCH_STATES
DEAD={'SOLD','RESERVED','PURCHASE_IN_PROGRESS','REMOVED'}
DEAL_PRICES = DEAL_STATES
WATCH_PRICES = WATCH_STATES

def reassess(record):
    from configuration import evidence
    if record.get('product_type')==tracking.CUSTOM:return dict(record,**assess(record))
    if is_goggles(record):
        from product_policy import parse as goggles_parse
        result=dict(record);parsed=goggles_parse(record.get('title',''),record.get('description',''),details=bool(record.get('details_confirmed')))
        if parsed['classification'] in {'REJECTED','NEEDS_MANUAL_REVIEW'}:result['classification']=parsed['classification']
        result['configuration_flags']=list(dict.fromkeys(record.get('configuration_flags',[])+parsed['configuration_flags']))
        result.update(assess(result));return result
    result=dict(record);cpu,ram,cls=parse(record.get('title','')+'\n'+record.get('description',''))
    result.update(cpu=cpu,ram_gb=ram)
    if result['classification']!='REJECTED' and cls in {'REJECTED','NEEDS_MANUAL_REVIEW'}: result['classification']=cls
    result['configuration_flags']=list(dict.fromkeys(record.get('configuration_flags',[])+evidence(record.get('title','')+'\n'+record.get('description',''))))
    result.update(assessment(cpu,result.get('asking_eur'),result['classification']))
    return result

def with_history(c,record):
    record=reassess(record)
    if record.get('details_confirmed') or record.get('source') not in {'authorized_browser_card','skelbiu_card'}: return record
    row=c.execute("SELECT body FROM listing_observations WHERE listing_id=? AND source IN ('authorized_browser_detail','skelbiu_detail','manual_import') ORDER BY utc_instant(observed_at) DESC,id DESC LIMIT 1",(record['id'],)).fetchone()
    if not row: return record
    detail=json.loads(row[0])
    if not detail.get('details_confirmed'): return record
    merged=dict(detail)
    for key in ('price','currency','asking_eur','fx','observed_at','source','price_basis','costs','cost_complete','delivered_eur','tier'):
        if key in record: merged[key]=record[key]
    for field in ('availability', 'delivery'):
        evidence_keys = (field + '_evidence', field + '_observed_at')
        if field in record or any(key in record for key in evidence_keys):
            for key in (field, *evidence_keys):
                if key in record:
                    merged[key] = record[key]
                else:
                    merged.pop(key, None)
    merged['specs_observed_at']=detail.get('specs_observed_at') or detail['observed_at']
    if record['classification']=='REJECTED': merged['classification']='REJECTED'
    merged.update(assess(merged))
    return reassess(merged)

def previous(c,marketplace):
    return {r['id']:with_history(c,r) for row in c.execute('SELECT current_json FROM listings WHERE id LIKE ?', (marketplace+':%',)) for r in [json.loads(row[0])]}

def last_attempt(c,record):
    row=c.execute('SELECT value FROM app_settings WHERE key=?',('detail_attempt:'+record['id'],)).fetchone()
    if row: return datetime.fromisoformat(row[0])
    if record.get('details_confirmed'): return datetime.fromisoformat(record.get('specs_observed_at') or record['observed_at'])
    return None

def mark_attempt(c,record,at=None):
    at=at or datetime.now(timezone.utc)
    c.execute('INSERT OR REPLACE INTO app_settings VALUES(?,?)',('detail_attempt:'+record['id'],at.isoformat()));c.commit()

def price_policy(record, asking_eur):
    # Price prioritization applies before the detail page has filled in RAM.
    return assess(record,asking_eur,classification='LIKELY_MATCH_UNVERIFIED')


def price_crossed(card, old):
    new_amount, old_amount = card.get('asking_eur'), old.get('asking_eur')
    if new_amount is None or old_amount is None or new_amount >= old_amount or card.get('currency') != old.get('currency'):
        return False
    current = price_policy(old, new_amount)['deal_state']
    previous_state = price_policy(old, old_amount)['deal_state']
    return current in DEAL_PRICES and current != previous_state


def changed_specs(card,old):
    if not card: return False
    changed=any(card.get(k) is not None and old.get(k) is not None and card[k]!=old[k] for k in ('cpu','ram_gb','product_type','goggles_model'))
    flags=set(card.get('configuration_flags',[]))-set(old.get('configuration_flags',[]))
    return changed or bool(flags & {'RAM_NOT_INSTALLED','OPTIONAL_CONFIGURATION','STORAGE_MISSING','POWER_ADAPTER_MISSING','DEFECTIVE','GOGGLES_MODEL_CONFLICT'})

def due(c,record,cfg,at=None,card=None):
    at=at or datetime.now(timezone.utc)
    last=last_attempt(c,record)
    # A newly observed threshold crossing overrides the long watchlist cooldown,
    # but failed attempts are still backed off for one hour.
    if card and (price_crossed(card,record) or changed_specs(card,record)):
        detail_stamp=record.get('specs_observed_at') or (record.get('observed_at') if record.get('details_confirmed') else None)
        successful=detail_stamp and last and datetime.fromisoformat(detail_stamp)>=last
        return last is None or bool(successful) or at-last>=timedelta(hours=1)
    price = record.get('asking_eur')
    policy = price_policy(record, price)
    ceiling = policy['cpu_max_asking_eur']
    state = policy['deal_state']
    ceiling = policy.get('product_max_asking_eur') if is_goggles(record) else ceiling
    low_priority = (ceiling is None and not is_goggles(record)) or state == 'ABOVE_HARD_LIMIT' or (ceiling is not None and price is not None and price > ceiling * 1.5)
    if low_priority:
        hours = cfg.get('low_priority_recheck_hours', 24)
    elif state in WATCH_PRICES:
        hours = cfg.get('above_target_recheck_hours', 6)
    else:
        hours = cfg.get('candidate_recheck_hours', 2)
    return last is None or at-last >= timedelta(hours=max(1, float(hours)))


def priority(record, old=None):
    hardware = old if old and old.get('details_confirmed') else record
    price = record.get('asking_eur')
    policy = price_policy(hardware, price)
    ceiling = policy['cpu_max_asking_eur']
    state = policy['deal_state']
    ratio = price / ceiling if price is not None and ceiling else float('inf')
    undersized = not is_goggles(hardware) and hardware.get('ram_gb') is not None and hardware['ram_gb'] < minimum_ram()
    if is_goggles(hardware):
        maximum=policy.get('product_max_asking_eur')
        ratio=price/maximum if price is not None and maximum else 1
        ceiling=maximum
    if old and price_crossed(record, old):
        band = 0
    elif state in {'WITHIN_CPU_TARGET','WATCH_MATCH','WITHIN_PRODUCT_TARGET'} and not undersized:
        band = 1
    elif state == 'NEGOTIATION_CANDIDATE' and not undersized:
        band = 2
    elif old and changed_specs(record, old):
        band = 3
    elif state in {'ABOVE_CPU_TARGET','ABOVE_PRODUCT_TARGET'} and ratio <= 1.5:
        band = 4
    elif ceiling is None and price is not None and price <= float(os.getenv('MAX_ASKING_PRICE_EUR', '175')):
        band = 5
    else:
        band = 6 if ceiling else 7
    return (band, hardware['classification'] == 'REJECTED', undersized, ratio, record['id'])


def plan(c,discovered,tracked,cfg,at=None):
    at=at or datetime.now(timezone.utc);limit=int(cfg.get('max_details',5))
    fresh=[];known=[];deferred=0
    for ident,r in discovered.items():
        if not tracking.enabled(r):continue
        if is_goggles(r) and assess(r)['deal_state'] in {'CATEGORY_DISABLED','MODEL_FILTERED'}:continue
        old=tracked.get(ident)
        if r['classification']=='REJECTED' or (old and old['availability'] in DEAD): continue
        if old and not due(c,old,cfg,at,r): deferred+=1;continue
        (known if old else fresh).append((r,old))
    for ident,r in tracked.items():
        if not tracking.enabled(r):continue
        if is_goggles(r) and assess(r)['deal_state'] in {'CATEGORY_DISABLED','MODEL_FILTERED'}:continue
        if ident in discovered or r['classification']=='REJECTED' or r['availability'] in DEAD: continue
        if due(c,r,cfg,at): known.append((r,r))
        else: deferred+=1
    fresh.sort(key=lambda x:priority(*x));known.sort(key=lambda x:priority(*x))
    # Known listings can never consume the slots reserved for new discovery.
    known_limit=max(0,min(int(cfg.get('max_rechecks',max(1,limit//3))),limit))
    new_reserve=min(len(fresh),math.ceil(limit*0.6))
    selected=[];watch_count=0
    def watch(item):
        r, old = item
        hardware = old if old and old.get('details_confirmed') else r
        return price_policy(hardware, r.get('asking_eur'))['deal_state'] in WATCH_PRICES
    watch_limit=max(0,int(cfg.get('max_above_target_details',1)))
    for item in fresh:
        if len(selected)>=new_reserve: break
        if watch(item) and watch_count>=watch_limit: continue
        selected.append(item);watch_count+=watch(item)
    selected_ids={r['id'] for r,_ in selected}
    rest=sorted([x for x in fresh+known if x[0]['id'] not in selected_ids],key=lambda x:priority(*x));known_count=0
    for item in rest:
        if len(selected)>=limit: break
        r,old=item
        if old and known_count>=known_limit: continue
        is_watch=watch(item)
        if is_watch and watch_count>=watch_limit: continue
        selected.append(item);known_count+=bool(old);watch_count+=is_watch
    # Promising new listings are ordered first; crossing alerts outrank ordinary rechecks.
    selected.sort(key=lambda x:priority(*x))
    return [r for r,_ in selected],dict(detail_candidates=len(fresh)+len(known),selected_details=len(selected),cooldown_deferred=deferred,new_selected=sum(r['id'] not in tracked for r,_ in selected),known_selected=sum(r['id'] in tracked for r,_ in selected))
