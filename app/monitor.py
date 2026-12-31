"""Mini PC monitor with imports, indexed discovery and explicitly authorized browser access."""
import argparse, tempfile, csv, fcntl, hashlib, html, io, json, os, re, sqlite3, sys, time, uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

UTC=timezone.utc
ROOT=Path(os.getenv('STATE_DIR','/state'))
from product_policy import assess as product_assessment, is_goggles, branded, parse as goggles_specs, DEAL_STATES, WATCH_STATES

import tracking

def now(): return datetime.now(UTC).isoformat()


def utc_instant(value):
    """Return one sortable representation, including for previously imported offsets."""
    if value is None:
        return None
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        return None
    return stamp.astimezone(UTC).isoformat(timespec='microseconds')


def envbool(k): return os.getenv(k,'false').lower()=='true'
def zone(): return ZoneInfo(os.getenv('TIMEZONE','Europe/Vilnius'))
def slots():
    value=os.getenv('SCHEDULE','hourly').strip()
    if value.lower()=='hourly': return [f'{h:02d}:00' for h in range(24)]
    if value.lower()=='half_hourly': return [f'{h:02d}:{minute:02d}' for h in range(24) for minute in (0,30)]
    result=sorted(set(v.strip() for v in value.split(',')))
    for value in result:
        datetime.strptime(value,'%H:%M')
    return result

def next_slot(at,times):
    # Iterate real UTC minutes so nonexistent local hours are skipped and repeated
    # DST hours both execute once, distinguished by their UTC offset.
    at=at.astimezone(UTC)
    candidate=at.replace(second=0,microsecond=0)+timedelta(minutes=1)
    for _ in range(3*24*60):
        local=candidate.astimezone(zone())
        if local.strftime('%H:%M') in times: return local
        candidate+=timedelta(minutes=1)
    raise ValueError('No schedule slot within three days')

def next_run(at=None):
    return next_slot(at or datetime.now(UTC),set(slots()))

def next_daily_report(at=None):
    return next_slot(at or datetime.now(UTC),{os.getenv('DAILY_REPORT_TIME','19:00')})

def next_event(at):
    check_at=next_run(at)
    if os.getenv('NOTIFY_MODE','deals_and_daily')=='deals_only': return check_at,True,False
    summary_at=next_daily_report(at)
    due=min(check_at,summary_at,key=lambda d:d.astimezone(UTC))
    return due,check_at.astimezone(UTC)==due.astimezone(UTC),summary_at.astimezone(UTC)==due.astimezone(UTC)

def should_notify(events):
    if os.getenv('NOTIFY_MODE','deals_and_daily')=='every_check': return True
    return bool(events)

def db():
    ROOT.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(os.getenv('DATABASE_PATH',str(ROOT/'watcher.sqlite')),timeout=30)
    c.row_factory=sqlite3.Row
    c.create_function('utc_instant', 1, utc_instant, deterministic=True)
    c.execute('PRAGMA journal_mode=WAL'); c.execute('PRAGMA foreign_keys=ON')
    c.executescript('''
    CREATE TABLE IF NOT EXISTS migrations(version INTEGER PRIMARY KEY);
    INSERT OR IGNORE INTO migrations VALUES(1);
    CREATE TABLE IF NOT EXISTS listings(id TEXT PRIMARY KEY,url TEXT NOT NULL,first_seen TEXT,last_seen TEXT,current_json TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS listing_observations(id INTEGER PRIMARY KEY,listing_id TEXT REFERENCES listings(id),observed_at TEXT,source TEXT,digest TEXT UNIQUE,body TEXT);
    CREATE INDEX IF NOT EXISTS observation_listing ON listing_observations(listing_id,observed_at);
    CREATE TABLE IF NOT EXISTS price_history(id INTEGER PRIMARY KEY,listing_id TEXT REFERENCES listings(id),observed_at TEXT,amount TEXT,currency TEXT,eur TEXT,source TEXT);
    CREATE INDEX IF NOT EXISTS price_listing ON price_history(listing_id,observed_at);
    CREATE TABLE IF NOT EXISTS availability_history(id INTEGER PRIMARY KEY,listing_id TEXT REFERENCES listings(id),observed_at TEXT,state TEXT);
    CREATE TABLE IF NOT EXISTS search_runs(id TEXT PRIMARY KEY,started TEXT,completed TEXT,kind TEXT,slot TEXT UNIQUE,outcome TEXT,counts TEXT,sources TEXT,report TEXT);
    CREATE TABLE IF NOT EXISTS source_health(source TEXT PRIMARY KEY,last_attempt TEXT,last_success TEXT,state TEXT,detail TEXT);
    CREATE TABLE IF NOT EXISTS alerts_sent(event_id TEXT PRIMARY KEY,listing_id TEXT,event TEXT,run_id TEXT,delivered_at TEXT);
    CREATE INDEX IF NOT EXISTS alerts_listing_event ON alerts_sent(listing_id,event);
    CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY REFERENCES search_runs(id),body TEXT,state TEXT,attempts INTEGER DEFAULT 0,next_attempt REAL DEFAULT 0,error TEXT);
    CREATE TABLE IF NOT EXISTS outbox_parts(run_id TEXT,part INTEGER,message_id TEXT,PRIMARY KEY(run_id,part));
    CREATE TABLE IF NOT EXISTS currency_rates(date TEXT,currency TEXT,rate TEXT,source TEXT,PRIMARY KEY(date,currency));
    CREATE TABLE IF NOT EXISTS shipping_estimates(listing_id TEXT,observed_at TEXT,body TEXT);
    CREATE TABLE IF NOT EXISTS app_settings(key TEXT PRIMARY KEY,value TEXT);
    ''')
    return c

def request_json(url,headers=None):
    with urlopen(Request(url,headers=headers or {}),timeout=25) as r: return json.load(r)

def rates_refresh(c):
    url='https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
    with urlopen(url,timeout=25) as r: tree=ET.fromstring(r.read())
    for el in tree.iter():
        if 'time' in el.attrib: date=el.attrib['time']
        if 'currency' in el.attrib: c.execute('INSERT OR REPLACE INTO currency_rates VALUES(?,?,?,?)',(date,el.attrib['currency'],el.attrib['rate'],url))
    c.commit()

def eur(c,amount,currency):
    if amount is None or amount=='': return None,None
    a=Decimal(str(amount)); currency=currency.upper()
    if a<0 or not a.is_finite(): raise ValueError('invalid monetary amount')
    if currency=='EUR': return float(a),{'date':None,'source':'EUR'}
    row=c.execute('SELECT * FROM currency_rates WHERE currency=? ORDER BY date DESC LIMIT 1',(currency,)).fetchone()
    if not row or (datetime.now(UTC).date()-datetime.fromisoformat(row['date']).date()).days>7: return None,None
    return float(a/Decimal(row['rate'])),dict(row)

from cpu_policy import parse as specs, assessment, minimum_ram

STATES={'AVAILABLE_CONFIRMED','SOLD','RESERVED','PURCHASE_IN_PROGRESS','REMOVED','UNKNOWN','ACCESS_BLOCKED'}
DEAD={'SOLD','RESERVED','PURCHASE_IN_PROGRESS','REMOVED'}

def normalize(c,r,source):
    u=urlsplit(r.get('url',''))
    skelbiu=u.hostname in {'skelbiu.lt','www.skelbiu.lt'}
    if u.scheme!='https' or not skelbiu and not re.fullmatch(r'(?:www\.)?vinted\.(?:lt|pl|de|fr|nl|lv|ee|it|es|cz|com|co.uk|be|at|pt|fi|se|dk)',u.hostname or ''): raise ValueError('expected direct HTTPS Vinted listing URL')
    match=re.match(r'/skelbimai/[^/]+-(\d+)\.html$',u.path) if skelbiu else re.match(r'/items/(\d+)(?:-|/|$)',u.path)
    if not match: raise ValueError('URL lacks numeric listing identity')
    ident=('skelbiu:' if skelbiu else 'vinted:')+match[1]
    title=str(r.get('title','')); description=str(r.get('description',''))
    cpu,ram,cls=specs(title+' '+description)
    if re.search(r'\b(charger|cable|power supply|chargeur|ladegerät)\b',title.lower()) and not re.search(r'\b(mini\s*pc|computer|komputer|ordinateur|rechner)\b',title.lower()):
        cpu=None; cls='REJECTED'
    if re.search(r'\b(nokia|oneplus|smartphone|smartfon|laptop|notebook|chromebook|gemibook|ideapad|vivobook|thinkpad|aspire|latitude|elitebook|probook|netbook|portable|nolan)\b',title.lower()): cls='REJECTED'
    if re.search(r'(?:samsung\s+n150|lenovo\s+3000)',title.lower()): cls='REJECTED'
    if skelbiu and not re.search(r'\b(mini|nuc|tiny|micro|larkbox|brix)\b',title.lower()): cls='NEEDS_MANUAL_REVIEW' if cls!='REJECTED' else cls
    if re.search(r'\b(motherboard|motininė|barebone|tuščias korpusas|tv box|sbc|defective|broken|neveikia)\b',title.lower()): cls='REJECTED'
    from configuration import evidence
    configuration_flags=evidence(title+'\n'+description)
    if 'MULTIPLE_CONFIGURATION_PRICES' in configuration_flags and cls!='REJECTED': cls='NEEDS_MANUAL_REVIEW'
    if re.search(r'\b(?:for|skirta)\s+mini\s*pc',title.lower()) or re.search(r'\b(?:sodimm|ram module|memory module|korpusas)\b',title.lower()): cls='REJECTED'
    if re.search(r'\b(?:broken|defective|neveikia|sugedęs)\b',description.lower()): cls='NEEDS_MANUAL_REVIEW' if cls!='REJECTED' else cls
    stamp=r.get('observed_at') or now()
    ts=datetime.fromisoformat(stamp)
    if ts.tzinfo is None or ts>datetime.now(UTC)+timedelta(minutes=5): raise ValueError('observed_at must be timezone aware and not future')
    stamp=utc_instant(stamp)
    manual=source=='manual_import' or (source in {'authorized_browser_detail','skelbiu_detail'} and envbool('ENABLE_AUTHORIZED_DIRECT_CHECKS'))
    trusted=manual and r.get('evidence_source') and r.get('details_confirmed') in (True,'true')
    fresh=(datetime.now(UTC)-ts.astimezone(UTC)).total_seconds()<int(os.getenv('VERIFICATION_TTL_HOURS','24'))*3600
    availability=r.get('availability','UNKNOWN') if manual else 'UNKNOWN'
    if availability not in STATES: raise ValueError('invalid availability state')
    delivery=r.get('delivery','UNKNOWN') if manual else 'UNKNOWN'
    if delivery not in {'UNKNOWN','DIRECT_LT_CONFIRMED','FORWARDER_CONFIRMED','COLLECTION_ONLY','COLLECTION_AVAILABLE','INELIGIBLE'}: raise ValueError('invalid delivery')
    availability_evidence = r.get('availability_evidence') if manual and fresh else None
    delivery_evidence = r.get('delivery_evidence') if manual and fresh else None
    if availability == 'AVAILABLE_CONFIRMED' and not availability_evidence:
        availability = 'UNKNOWN'
    if delivery.endswith('CONFIRMED') and not delivery_evidence:
        delivery = 'UNKNOWN'
    if cls=='LIKELY_MATCH_UNVERIFIED' and trusted and fresh: cls='VERIFIED_MATCH'
    if delivery=='INELIGIBLE' or delivery=='COLLECTION_ONLY' and not skelbiu: cls='REJECTED'
    currency=r.get('currency','EUR').upper()
    amount=r.get('price'); amount=None if amount in ('',None) else str(Decimal(str(amount)))
    converted,fx=eur(c,amount,currency)
    # Price is assessed separately; retain above-target hardware for later rechecks.
    components=[]
    required=['buyer_fee','seller_shipping']
    if delivery=='FORWARDER_CONFIRMED' or r.get('route')=='forwarder': required+=['forwarding','local_delivery']
    required+=['additional_charges']
    for key in required:
        p=r.get('costs',{}).get(key,{})
        valid=p.get('source') and p.get('timestamp') and p.get('status') in {'confirmed','estimated'}
        if valid:
            part_ts=datetime.fromisoformat(p['timestamp'])
            valid=part_ts.tzinfo is not None and part_ts<=datetime.now(UTC)+timedelta(minutes=5)
        a=p.get('amount') if valid else None
        v,rate=eur(c,a,p.get('currency','EUR'))
        components.append(dict(name=key,amount=a,currency=p.get('currency','EUR'),eur=v,source=p.get('source'),timestamp=p.get('timestamp'),status=p.get('status','UNKNOWN'),lower_bound=bool(p.get('lower_bound')),fx=rate))
    complete=converted is not None and all(p['eur'] is not None and not p.get('lower_bound') for p in components)
    total=round(converted+sum(p['eur'] or 0 for p in components),2) if converted is not None else None
    risks=[]
    if converted is not None and converted<50: risks.append('Unusually low asking price; inspect listing carefully')
    if re.search(r'(no|without|sans|ohne)\s+(power|ac|adapter|chargeur|netzteil)',description.lower()): risks.append('Power adapter may be missing')
    if not complete: risks.append('Delivered total incomplete: unknown charges are not zero')
    tier=None
    if complete:
        for threshold in map(float,os.getenv('PRIORITY_THRESHOLDS','75,100,125,150,175').split(',')):
            if total<threshold: tier=f'Below EUR {threshold:g} (estimate)'; break
    result=dict(id=ident,marketplace='skelbiu' if skelbiu else 'vinted',seller_location=r.get('seller_location'),seller_type=r.get('seller_type','UNKNOWN'),created_at=r.get('created_at'),refreshed_at=r.get('refreshed_at'),warranty=r.get('warranty','UNKNOWN'),thumbnail=r.get('thumbnail'),url=f'https://{u.hostname}{u.path}',country=r.get('country',u.hostname.split('.')[-1].upper()),title=title,description=description,cpu=cpu,ram_gb=ram,classification=cls,availability=availability,delivery=delivery,price=amount,currency=currency,asking_eur=converted,fx=fx,costs=components,delivered_eur=total,cost_complete=complete,tier=tier,risks=risks,source=source,evidence_source=r.get('evidence_source',source),observed_at=stamp,details_confirmed=bool(trusted),price_basis='MARKET_DISPLAY' if source.startswith('authorized_browser') else 'SELLER_SUPPLIED',seller_country=r.get('seller_country'),condition=r.get('condition','UNKNOWN'),model=r.get('model'),manufacturer=r.get('manufacturer'),storage=r.get('storage','UNKNOWN'),power_adapter=r.get('power_adapter','UNKNOWN'))
    result['configuration_flags']=configuration_flags
    result['risks'].extend(configuration_flags)
    result['specs_observed_at']=stamp if trusted else None
    result.update(
        availability_evidence=availability_evidence,
        availability_observed_at=stamp if availability_evidence and availability != 'UNKNOWN' else None,
        delivery_evidence=delivery_evidence,
        delivery_observed_at=stamp if delivery_evidence else None,
    )
    result['product_type']='mini_pc'
    if branded(title) and not tracking.mobula_model(title):
        goggles=goggles_specs(title,description,details=bool(trusted and fresh))
        result.update(goggles)
        result['risks']=[risk for risk in risks if risk not in configuration_flags]
        result['risks'].extend(goggles['configuration_flags'])
    elif (model := tracking.mobula_model(title)):
        result.update(
            product_type=tracking.MOBULA, model=model, cpu=None, ram_gb=None,
            classification='LIKELY_MATCH_UNVERIFIED' if tracking.mobula_candidate(title, description) else 'REJECTED',
            configuration_flags=[],
        )
    elif (term := tracking.term_match(title, description)) and not __import__('browser_source').pc_candidate_hint(title):
        result.update(product_type=tracking.CUSTOM, watch_term=term, cpu=None, ram_gb=None,
                      classification='LIKELY_MATCH_UNVERIFIED', configuration_flags=[])
    result.update(product_assessment(result))
    if not r.get('seller_country'): result['risks'].append('Seller country unverified')
    result['idle_power_w']=r.get('idle_power_w') if r.get('idle_power_source') else None
    result['idle_power_source']=r.get('idle_power_source')
    result['ac_recovery']=r.get('ac_recovery','UNKNOWN') if r.get('ac_recovery_source') else 'UNKNOWN'
    return result

def in_buyer_scope(r):
    if tracking.title_matches('stokke tripp trapp', r.get('title') or ''):
        seller_country = (r.get('seller_country') or '').strip().upper()
        if seller_country and seller_country != 'LT':
            return False
        if not seller_country and not (r['id'].startswith('skelbiu:')
                                      and (r.get('seller_location') or '').strip()):
            return False
    buyer=os.getenv('BUYER_MARKET','').strip().upper()
    if r['id'].startswith('skelbiu:'): return True
    if not buyer: return True
    allowed={v.strip().upper() for v in os.getenv('ALLOWED_SELLER_COUNTRIES','LT,PL,FI,LV,EE').split(',')}
    seller=r.get('seller_country') or (r.get('country') if r['source']=='manual_import' else None)
    if seller and seller.upper() not in allowed: return False
    # Foreign public catalogues expose routes unavailable to the Lithuanian account.
    # A source-domain country is NOT proof of the seller's physical location.
    if r['source']!='manual_import':
        return (urlsplit(r['url']).hostname or '').removeprefix('www.')=='vinted.'+buyer.lower()
    return True

def rank(r):
    r.update(product_assessment(r))
    p=r.get('cpu_reference',{})
    return (r.get('deal_state') not in DEAL_STATES,r['availability'] in DEAD,not confirmed(r),-(r.get('below_target_eur') or 0),-(p.get('reference_performance_pct') or 0),r.get('idle_power_w') is None,r.get('idle_power_w') or 0,not r['cost_complete'],r['delivered_eur'] if r['delivered_eur'] is not None else float('inf'))

CONFIRMED_DELIVERY = {'DIRECT_LT_CONFIRMED', 'FORWARDER_CONFIRMED'}


def evidence_stamp(record, field):
    # Legacy snapshots lack per-field timestamps. Cards left the detail timestamp intact.
    return record.get(field + '_observed_at', record.get('specs_observed_at') or record.get('observed_at'))


def evidence_fresh(stamp, at):
    return bool(stamp and -timedelta(minutes=5) <= at - datetime.fromisoformat(stamp)
                < timedelta(hours=int(os.getenv('VERIFICATION_TTL_HOURS', '24'))))


def preserve_checkout(current, previous):
    if not previous or current['delivery'] != 'UNKNOWN' or current.get('delivery_observed_at'):
        return
    old_stamp = evidence_stamp(previous, 'delivery')
    at = datetime.fromisoformat(current['observed_at'])
    if not evidence_fresh(old_stamp, at):
        return
    if previous['delivery'] not in CONFIRMED_DELIVERY:
        if previous.get('delivery_evidence') and previous['delivery'] == 'UNKNOWN':
            current.update(delivery_observed_at=old_stamp, delivery_evidence=previous['delivery_evidence'])
        return
    current.update(delivery=previous['delivery'], delivery_observed_at=old_stamp,
                   delivery_evidence=previous.get('delivery_evidence'))

    # Delivery remains possible after a price change, but old checkout charges
    # only apply to the same asking amount and currency.
    old_price, new_price = previous.get('price'), current.get('price')
    same_asking = (old_price is not None and new_price is not None
                   and current['currency'] == previous['currency'] and Decimal(old_price) == Decimal(new_price))
    costs = {part['name']: part for part in current['costs']}
    if same_asking:
        for part in previous.get('costs', []):
            name = part['name']
            existing = costs.get(name, {})
            if (part.get('status') == 'confirmed' and part.get('eur') is not None and not part.get('lower_bound')
                    and evidence_fresh(part.get('timestamp'), at)
                    and (existing.get('status') != 'confirmed' or existing.get('eur') is None)):
                costs[name] = part
    if current['delivery'] == 'FORWARDER_CONFIRMED':
        for name in ('forwarding', 'local_delivery'):
            costs.setdefault(name, {'name': name, 'amount': None, 'eur': None, 'status': 'UNKNOWN'})
    if same_asking or current['delivery'] == 'FORWARDER_CONFIRMED':
        current['costs'] = list(costs.values())
        asking = current.get('asking_eur')
        current['cost_complete'] = asking is not None and all(
            part.get('eur') is not None and not part.get('lower_bound') for part in current['costs'])
        current['delivered_eur'] = (round(asking + sum(part.get('eur') or 0 for part in current['costs']), 2)
                                    if asking is not None else None)
        if current['cost_complete']:
            current['risks'] = [risk for risk in current['risks']
                                if risk != 'Delivered total incomplete: unknown charges are not zero']


def confirmed(r,at=None):
    at = at or datetime.now(UTC)
    current_policy = product_assessment(r)
    return (in_buyer_scope(r) and (is_goggles(r) or (r.get('ram_gb') or 0) >= minimum_ram())
            and r['classification'] == 'VERIFIED_MATCH'
            and evidence_fresh(r.get('specs_observed_at') or r['observed_at'], at)
            and r['availability'] == 'AVAILABLE_CONFIRMED'
            and evidence_fresh(evidence_stamp(r, 'availability'), at)
            and r['delivery'] in CONFIRMED_DELIVERY
            and evidence_fresh(evidence_stamp(r, 'delivery'), at)
            and current_policy['deal_state'] in {'WITHIN_CPU_TARGET','WATCH_MATCH','WITHIN_PRODUCT_TARGET'})

def merge_card(card, detail):
    merged = dict(detail)
    keys = ('price', 'currency', 'asking_eur', 'fx', 'observed_at', 'source', 'price_basis')
    merged.update({key: card[key] for key in keys})
    flags = card.get('configuration_flags', [])
    conflict = any(card.get(key) is not None and detail.get(key) is not None and card[key] != detail[key]
                   for key in ('cpu', 'ram_gb','product_type','goggles_model'))
    merged['latest_card'] = {key: card.get(key) for key in ('title', 'cpu', 'ram_gb','product_type','goggles_model', 'observed_at', 'evidence_source')}
    merged['configuration_flags'] = list(dict.fromkeys(
        detail.get('configuration_flags', []) + flags + (['CARD_SPECIFICATION_CONFLICT'] if conflict else [])))
    if card['classification'] == 'REJECTED':
        merged['classification'] = 'REJECTED'
    elif conflict or set(flags) & {'RAM_NOT_INSTALLED', 'OPTIONAL_CONFIGURATION', 'STORAGE_MISSING',
                                  'POWER_ADAPTER_MISSING', 'MULTIPLE_CONFIGURATION_PRICES','GOGGLES_MODEL_CONFLICT'}:
        merged['classification'] = 'NEEDS_MANUAL_REVIEW'
        issue = 'Search card changes configuration claims; detail verification required'
        merged['risks'] = list(dict.fromkeys(detail.get('risks', []) + [issue]))
    at = datetime.fromisoformat(card['observed_at'])
    merged['specs_observed_at'] = detail.get('specs_observed_at') or detail['observed_at']
    if merged['classification'] == 'VERIFIED_MATCH' and not evidence_fresh(merged['specs_observed_at'], at):
        merged['classification'] = 'LIKELY_MATCH_UNVERIFIED'
    merged['availability_observed_at'] = evidence_stamp(detail, 'availability')
    if merged['availability'] == 'AVAILABLE_CONFIRMED' and not evidence_fresh(merged['availability_observed_at'], at):
        merged.update(availability='UNKNOWN', availability_observed_at=None, availability_evidence=None)
    merged.update(product_assessment(merged))
    # Cards refresh the asking price. Only fresh matching checkout evidence can add costs.
    for key in ('delivery', 'delivery_observed_at', 'delivery_evidence', 'costs',
                'cost_complete', 'delivered_eur', 'tier'):
        if key in card:
            merged[key] = card[key]
    preserve_checkout(merged, detail)
    return merged


def previously_confirmed(c, listing_id):
    # A previous price or availability alert may already have shown a fully verified listing.
    rows = c.execute(
        "SELECT body FROM listing_observations WHERE listing_id=? AND json_extract(body, '$.classification')='VERIFIED_MATCH'",
        (listing_id,),
    )
    for row in rows:
        record = json.loads(row[0])
        if confirmed(record, at=datetime.fromisoformat(record['observed_at'])):
            return True
    return False


def observe(c,r,run_id):
    old=c.execute('SELECT * FROM listings WHERE id=?',(r['id'],)).fetchone()
    prev=json.loads(old['current_json']) if old else None
    if prev:
        from detail_policy import with_history
        prev=with_history(c,prev)
    if prev and datetime.fromisoformat(r['observed_at']) < datetime.fromisoformat(prev['observed_at']):
        return 'NO_CHANGE', None
    if (prev and prev.get('details_confirmed') and r['source'] in {'authorized_browser_card', 'skelbiu_card'}
            and not r.get('details_confirmed')):
        merged = merge_card(r, prev)
        r.clear()
        r.update(merged)
    preserve_checkout(r, prev)
    # Search cards/unknown status cannot revive a confirmed sold/reserved listing.
    if prev and prev['availability'] in DEAD and r['availability']=='UNKNOWN':
        r.update(availability=prev['availability'], availability_evidence=prev.get('availability_evidence'),
                 availability_observed_at=evidence_stamp(prev, 'availability'))
    history=[dict(x) for x in c.execute('SELECT amount,currency,eur,observed_at FROM price_history WHERE listing_id=? ORDER BY utc_instant(observed_at),id',(r['id'],))]
    comparable=[x for x in history if x['currency']==r['currency']]
    r['original_asking_price']=comparable[0]['amount'] if comparable else r['price']
    prices=[Decimal(x['amount']) for x in comparable]+([Decimal(r['price'])] if r['price'] is not None else [])
    r['lowest_asking_price']=str(min(prices)) if prices else None
    from notifications import comparable_prices, price_basis
    previous_price = prev
    if prev and prev['price'] is None and r['price'] is not None and history:
        # A price-less observation must not erase the last known asking price.
        # Use the latest priced observation even if its evidence is incompatible.
        row = c.execute(
            "SELECT body FROM listing_observations WHERE listing_id=? AND json_extract(body, '$.price') IS NOT NULL ORDER BY id DESC LIMIT 1",
            (r['id'],),
        ).fetchone()
        previous_price = json.loads(row[0]) if row else None
    comparable_now = comparable_prices(r, previous_price)
    price_decreased = comparable_now and Decimal(r['price']) < Decimal(previous_price['price'])
    if price_decreased:
        before = Decimal(previous_price['price'])
        decrease = before - Decimal(r['price'])
        r['last_price_decrease']={'amount':str(decrease),'currency':r['currency'],'percent':float(decrease/before*100) if before else None,'observed_at':r['observed_at'],'basis':price_basis(r)}
    elif prev and prev.get('last_price_decrease'): r['last_price_decrease']=prev['last_price_decrease']
    body=json.dumps(r,sort_keys=True); digest=hashlib.sha256(body.encode()).hexdigest()
    if c.execute('SELECT 1 FROM listing_observations WHERE digest=?',(digest,)).fetchone(): return 'NO_CHANGE',None
    eligible = (tracking.enabled(r) and
        r.get('deal_state') in DEAL_STATES
        and in_buyer_scope(r) and r['classification'] != 'REJECTED' and r['availability'] not in DEAD
    )
    event = 'NO_CHANGE'
    if eligible:
        if prev and prev['availability'] in DEAD and r['availability'] == 'AVAILABLE_CONFIRMED':
            event = 'RETURNED_TO_AVAILABLE'
        elif price_decreased:
            if previous_price.get('deal_state') in WATCH_STATES and r['deal_state'] in {'WITHIN_CPU_TARGET','WITHIN_PRODUCT_TARGET'}:
                event = 'CROSSED_PRODUCT_TARGET' if is_goggles(r) else 'CROSSED_CPU_TARGET'
            else:
                event = 'DISPLAY_PRICE_DECREASE_UNVERIFIED' if price_basis(r) == 'MARKET_DISPLAY' else 'PRICE_DROP'
        else:
            prior_alerts = {row[0] for row in c.execute('SELECT DISTINCT event FROM alerts_sent WHERE listing_id=?', (r['id'],))}
            if (
                'NEW_VERIFIED_MATCH' not in prior_alerts and confirmed(r)
                and (not prior_alerts or not previously_confirmed(c, r['id']))
            ):
                event = 'NEW_VERIFIED_MATCH'
            elif not prior_alerts:
                event = 'NEW_UNVERIFIED_CANDIDATE'
    c.execute('INSERT INTO listings VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen,current_json=excluded.current_json',(r['id'],r['url'],r['observed_at'],r['observed_at'],body))
    c.execute('INSERT INTO listing_observations(listing_id,observed_at,source,digest,body) VALUES(?,?,?,?,?)',(r['id'],r['observed_at'],r['source'],digest,body))
    if r['price'] is not None: c.execute('INSERT INTO price_history(listing_id,observed_at,amount,currency,eur,source) VALUES(?,?,?,?,?,?)',(r['id'],r['observed_at'],r['price'],r['currency'],r['asking_eur'],r['source']))
    if not prev or prev['availability']!=r['availability']: c.execute('INSERT INTO availability_history(listing_id,observed_at,state) VALUES(?,?,?)',(r['id'],r['observed_at'],r['availability']))
    c.execute('INSERT INTO shipping_estimates VALUES(?,?,?)',(r['id'],r['observed_at'],json.dumps(r['costs'])))
    if event != 'NO_CHANGE':
        eid=hashlib.sha256((r['id']+digest+event).encode()).hexdigest()
        c.execute('INSERT OR IGNORE INTO alerts_sent VALUES(?,?,?,?,NULL)',(eid,r['id'],event,run_id))
        return event, previous_price if price_decreased else prev
    return 'NO_CHANGE',prev

def load_file(p):
    if p.suffix=='.json':
        v=json.loads(p.read_text()); return v if isinstance(v,list) else [v]
    if p.suffix=='.csv': return list(csv.DictReader(io.StringIO(p.read_text())))
    text=p.read_text(); urls=re.findall(r'https://(?:www\.)?vinted\.[a-z.]+/items/\d+[^\s]*',text)
    return [{'url':u,'description':text} for u in urls]

def health(c,source,state,detail):
    stamp=now()
    c.execute('INSERT INTO source_health VALUES(?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET last_attempt=excluded.last_attempt,last_success=COALESCE(excluded.last_success,source_health.last_success),state=excluded.state,detail=excluded.detail',(source,stamp,stamp if state=='OK' else None,state,detail))

QUERIES=['N100 mini PC','N100 16GB','N150 16GB','N97 16GB','Beelink N100','GMKtec N150','mini komputer N100','mini PC 16 Go N100','mini Rechner N100','mini ordinateur Intel N100','NiPoGi N97','Chuwi Larkbox','ACEMAGIC N150','MINISFORUM N100','Trigkey N100','Firebat N100','BMAX N100','Morefine N100','Topton N100','Kingnovy N100']

def collect_brave(c, records, statuses):
    key = os.getenv('BRAVE_API_KEY')
    if not key or not envbool('BRAVE_STORAGE_LICENSE_CONFIRMED'):
        state = 'DISABLED' if envbool('ENABLE_AUTHORIZED_DIRECT_CHECKS') else 'UNAVAILABLE'
        message = 'API key and plan permitting result storage required'
        statuses.append({'source': 'brave', 'state': state, 'error': message})
        health(c, 'brave', state, message)
        return

    query = None
    try:
        cfg = Path('/config/search.json')
        queries = json.loads(cfg.read_text()).get('queries', QUERIES) if cfg.exists() else QUERIES
        market = os.getenv('BUYER_MARKET')
        domains = [market.lower()] if market else ['lt', 'pl', 'fi', 'lv', 'ee']
        for domain in domains:
            for term in queries:
                query = f'site:vinted.{domain}/items/ {term}'
                result = request_json('https://api.search.brave.com/res/v1/web/search?' + urlencode({'q': query, 'count': 20}),
                                      {'X-Subscription-Token': key, 'Accept': 'application/json'})
                count = 0
                for hit in result.get('web', {}).get('results', []):
                    try:
                        record = normalize(c, {'url': hit.get('url', ''), 'title': hit.get('title', ''),
                                               'description': hit.get('description', '')}, 'brave_index')
                    except ValueError:
                        continue
                    records.append(record)
                    count += 1
                statuses.append({'source': 'brave', 'query': query, 'state': 'INDEXED_DISCOVERY_ONLY', 'count': count})
                health(c, 'brave', 'OK', query)
                time.sleep(float(os.getenv('SEARCH_INTERVAL_SECONDS', '1.1')))
    except Exception as e:
        code = getattr(e, 'code', None)
        state = 'RATE_LIMIT' if code == 429 else 'ACCESS_BLOCKED' if code in {401, 403} else 'SEARCH_PROVIDER_FAILURE'
        error = type(e).__name__
        status = {'source': 'brave', 'state': state, 'error': error}
        if query is not None:
            status['query'] = query
        statuses.append(status)
        health(c, 'brave', state, error)


def sources(c):
    records=[]; statuses=[]; files=[]
    for p in sorted((ROOT/'inbox').glob('*')):
        if p.suffix not in {'.json','.csv','.txt'}: continue
        try:
            rows=load_file(p)
            normalized=[normalize(c,r,'manual_import') for r in rows]
            records+=normalized; files.append(p)
            statuses.append({'source':p.name,'state':'MANUAL_IMPORT','count':len(rows)})
        except Exception as e: statuses.append({'source':p.name,'state':'PARSING_FAILURE','error':type(e).__name__+': '+str(e)[:150]})
    health(c,'manual_import','PARSING_FAILURE' if any(s['state']=='PARSING_FAILURE' for s in statuses) else 'OK','Inbox read; '+str(len(records))+' observations')
    c.commit()
    selected_source = os.getenv('CHECK_SOURCE', 'all')
    if selected_source in {'all', 'vinted'}:
        collect_brave(c, records, statuses)
    else:
        statuses.append({'source': 'brave', 'state': 'DISABLED', 'error': 'Not selected by --source'})
    if envbool('ENABLE_AUTHORIZED_DIRECT_CHECKS') and selected_source in {'all','vinted'}:
        c.commit()
        try:
            from browser_source import collect
            browser_records,browser_statuses=collect(ROOT,normalize,c)
            records+=browser_records; statuses+=browser_statuses
            failed=any(s['state'] in {'ACCESS_BLOCKED','LOGIN_REQUIRED','RATE_LIMIT','PARTIAL_CHECK','UNAVAILABLE','PARSING_FAILURE','SOURCE_UNAVAILABLE','SEARCH_PROVIDER_FAILURE'} for s in browser_statuses)
            health(c,'authorized_browser','PARTIAL_CHECK' if failed else 'OK',json.dumps(browser_statuses))
        except Exception as e:
            statuses.append({'source':'authorized_browser','state':'SEARCH_PROVIDER_FAILURE','error':type(e).__name__+': '+str(e)[:150]})
            health(c,'authorized_browser','FAILED',type(e).__name__)
    else:
        statuses.append({'source':'direct_vinted','state':'DISABLED','error':'Not selected by --source' if envbool('ENABLE_AUTHORIZED_DIRECT_CHECKS') else 'Authorized browser access not enabled'})
    if envbool('ENABLE_AUTHORIZED_DIRECT_CHECKS') and selected_source in {'all','skelbiu'}:
        try:
            from skelbiu_source import collect as collect_skelbiu
            rr,ss=collect_skelbiu(ROOT,normalize,c); records+=rr; statuses+=ss
            health(c,'skelbiu','PARTIAL_CHECK' if any(x['state'] not in {'AUTHORIZED_BROWSER_CHECK','NO_USABLE_RESULTS'} for x in ss) else 'OK',json.dumps(ss))
        except Exception as e:
            statuses.append({'source':'skelbiu','state':'SEARCH_PROVIDER_FAILURE','error':type(e).__name__})
            health(c,'skelbiu','FAILED',type(e).__name__)
    return records,statuses,files

def report(run_id,kind,statuses,records,events):
    counts={k:sum(r['classification']==k for r in records) for k in ['VERIFIED_MATCH','LIKELY_MATCH_UNVERIFIED','NEEDS_MANUAL_REVIEW','REJECTED']}
    counts['notification_format']=2
    states={s['state'] for s in statuses}
    outcome='PARTIAL_CHECK' if states & {'UNAVAILABLE','PARSING_FAILURE','RATE_LIMIT','ACCESS_BLOCKED','SEARCH_PROVIDER_FAILURE','LOGIN_REQUIRED','PARTIAL_CHECK','SOURCE_UNAVAILABLE'} else 'AUTHORIZED_BROWSER_CHECK' if 'AUTHORIZED_BROWSER_CHECK' in states else 'NO_USABLE_RESULTS' if 'NO_USABLE_RESULTS' in states else 'INDEXED_DISCOVERY_ONLY' if 'INDEXED_DISCOVERY_ONLY' in states else 'MANUAL_IMPORT'
    lines=[f'Mini PC watcher — {datetime.now(zone()).isoformat(timespec="minutes")}',f'Run: {run_id} ({kind})',f'Outcome: {outcome}',f'Observed unique listings: {len(records)}; accepted specs: {counts["VERIFIED_MATCH"]}; likely: {counts["LIKELY_MATCH_UNVERIFIED"]}; manual review: {counts["NEEDS_MANUAL_REVIEW"]}; rejected: {counts["REJECTED"]}',f'Fully confirmed this run: {sum(confirmed(r) for r in records)}', ('Authorized public-browser access enabled; delivery unverified. Full live catalogue NOT searched.' if envbool('ENABLE_AUTHORIZED_DIRECT_CHECKS') else 'Direct Vinted verification: disabled. Full live catalogue NOT searched.')]
    if os.getenv('BUYER_MARKET'):
        lines.append('Buyer market: '+os.environ['BUYER_MARKET']+'; connected seller markets: '+os.getenv('ALLOWED_SELLER_COUNTRIES','LT,PL,FI,LV,EE')+' (mainland Finland). Delivery requires checkout verification.')
    groups={}
    for status in statuses:
        key=(status['source'],status['state']); group=groups.setdefault(key,{'count':0,'errors':set()})
        group['count']+=1
        if status.get('error'): group['errors'].add(status['error'])
    for (source,state),group in groups.items():
        lines.append(f'Source {source}: {state} ({group["count"]} checks)'+(' — '+'; '.join(sorted(group['errors'])) if group['errors'] else ''))
    if not events: lines.append('No new verified deals or comparable asking-price drops established. No fresh input does not mean no listings exist.')
    for section in (True,False):
        group=[(r,e,p) for r,e,p in events if confirmed(r)==section]
        if group: lines.append('\nCONFIRMED DEALS' if section else '\nUNVERIFIED CANDIDATES / EVENTS')
        for r,e,p in sorted(group,key=lambda x:rank(x[0])):
            from notifications import format_alert
            lines.append(format_alert(r,e,p))
    lines += ['Telegram: '+('configured; delivery tracked in outbox' if envbool('ENABLE_TELEGRAM') and os.getenv('TELEGRAM_BOT_TOKEN') and os.getenv('TELEGRAM_CHAT_ID') else 'UNAVAILABLE — report retained pending configuration'),f'Next scheduled: {next_run().isoformat()}']
    return '\n'.join(lines),counts,outcome

def flush(c, *, part_limit=4):
    with (ROOT/'outbox.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return
        _flush(c, part_limit=part_limit)

def _flush(c, *, part_limit=4):
    if not (envbool('ENABLE_TELEGRAM') and os.getenv('TELEGRAM_BOT_TOKEN') and os.getenv('TELEGRAM_CHAT_ID')): return
    parts_attempted = 0
    due = c.execute(
        "SELECT * FROM outbox WHERE state='PENDING' AND attempts<5 AND next_attempt<=? ORDER BY rowid LIMIT ?",
        (time.time(), -1 if part_limit is None else part_limit),
    ).fetchall()
    for row in due:
        if os.getenv('NOTIFY_MODE')=='deals_only':
            item_event=c.execute("SELECT 1 FROM alerts_sent WHERE run_id=? AND event IN ('NEW_VERIFIED_MATCH','NEW_UNVERIFIED_CANDIDATE','PRICE_DROP','DISPLAY_PRICE_DECREASE_UNVERIFIED','RETURNED_TO_AVAILABLE','CROSSED_CPU_TARGET','CROSSED_PRODUCT_TARGET') LIMIT 1",(row['id'],)).fetchone()
            if not item_event:
                c.execute("UPDATE outbox SET state='LOCAL_ONLY',error='Suppressed by items-only notification preference' WHERE id=?",(row['id'],));c.commit();continue
        try:
            # Stable plain-text chunks; Telegram supports clickable raw URLs. Persist each confirmed part.
            metadata=c.execute('SELECT counts FROM search_runs WHERE id=?',(row['id'],)).fetchone()
            modern=bool(metadata and json.loads(metadata[0] or '{}').get('notification_format')==2)
            from notifications import message_chunks
            chunks=message_chunks(row['body']) if modern else [row['body'][i:i+3500] for i in range(0,len(row['body']),3500)]
            for i,chunk in enumerate(chunks):
                if c.execute('SELECT 1 FROM outbox_parts WHERE run_id=? AND part=?',(row['id'],i)).fetchone(): continue
                if part_limit is not None and parts_attempted >= part_limit:
                    return
                parts_attempted += 1
                payload=json.dumps({'chat_id':os.environ['TELEGRAM_CHAT_ID'],'text':html.escape(chunk),'parse_mode':'HTML','link_preview_options':{'is_disabled':True}}).encode()
                url='https://api.telegram.org/bot'+os.environ['TELEGRAM_BOT_TOKEN']+'/sendMessage'
                with urlopen(Request(url,data=payload,headers={'Content-Type':'application/json'}),timeout=20) as response: result=json.load(response)
                if not result.get('ok'): raise RuntimeError('Telegram rejected request')
                c.execute('INSERT INTO outbox_parts VALUES(?,?,?)',(row['id'],i,str(result['result']['message_id']))); c.commit()
            c.execute("UPDATE outbox SET state='DELIVERED',error=NULL WHERE id=?",(row['id'],))
            c.execute('UPDATE alerts_sent SET delivered_at=? WHERE run_id=?',(now(),row['id'])); c.commit()
        except Exception as e:
            # Never log request URLs: they contain the bot token.
            c.execute("UPDATE outbox SET state='PENDING',attempts=attempts+1,next_attempt=?,error=? WHERE id=?",(time.time()+min(3600,30*2**row['attempts']),type(e).__name__,row['id'])); c.commit()

def resource_snapshot():
    """Container cgroup counters, never interpreted as electricity usage."""
    result={}
    for name in ('memory.current','memory.peak','pids.current'):
        try: result[name]=int((Path('/sys/fs/cgroup')/name).read_text().strip())
        except (OSError,ValueError): result[name]=None
    try:
        cpu=dict(line.split() for line in Path('/sys/fs/cgroup/cpu.stat').read_text().splitlines())
        result['cpu_usage_usec']=int(cpu['usage_usec'])
    except (OSError,ValueError,KeyError): result['cpu_usage_usec']=None
    return result

def check(kind='manual',slot=None):
    token=tracking.CURRENT.set(tracking.DEFAULT)
    try:return _check(kind,slot)
    finally:tracking.CURRENT.reset(token)

def _check(kind,slot):
    ROOT.mkdir(parents=True,exist_ok=True)
    with (ROOT/'execution.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return {'state':'BUSY'}
        c=db(); run_id=str(uuid.uuid4()); start=now(); tick=time.monotonic(); usage_before=resource_snapshot()
        if slot and c.execute('SELECT 1 FROM search_runs WHERE slot=?',(slot,)).fetchone(): return {'state':'ALREADY_COMPLETED'}
        tracking.CURRENT.set(tracking.load(c))
        try: records,statuses,files=sources(c)
        except Exception as e:
            records,files=[],[]
            statuses=[{'source':'source_pipeline','state':'SEARCH_PROVIDER_FAILURE','error':type(e).__name__}]
        # Prefer direct evidence over an index, then order direct evidence by
        # observation time. Source strength breaks ties.
        evidence_order = {'brave_index': 0, 'authorized_browser_card': 1, 'skelbiu_card': 1,
                          'authorized_browser_detail': 2, 'skelbiu_detail': 2, 'manual_import': 3}

        def observation_order(record):
            source = record['source']
            return (source != 'brave_index', utc_instant(record['observed_at']), evidence_order.get(source, 0))

        unique = {}
        for record in records:
            previous = unique.get(record['id'])
            if previous is not None:
                if observation_order(previous) > observation_order(record):
                    record, previous = previous, record
                if (record['source'] in {'authorized_browser_card', 'skelbiu_card'}
                        and previous.get('details_confirmed') and not record.get('details_confirmed')):
                    record = merge_card(record, previous)
                else:
                    preserve_checkout(record, previous)
            unique[record['id']] = record
        records = list(unique.values())
        events = []
        known_ids = {row[0] for row in c.execute('SELECT id FROM listings')}
        with c:
            for r in records:
                if r['source'] == 'brave_index' and r['id'] in known_ids:
                    old = c.execute('SELECT current_json FROM listings WHERE id=?', (r['id'],)).fetchone()
                    if json.loads(old[0])['source'] != 'brave_index':
                        continue
                e,p=observe(c,r,run_id)
                if e in {'NEW_VERIFIED_MATCH','NEW_UNVERIFIED_CANDIDATE','PRICE_DROP','DISPLAY_PRICE_DECREASE_UNVERIFIED','RETURNED_TO_AVAILABLE','CROSSED_CPU_TARGET','CROSSED_PRODUCT_TARGET'}: events.append((r,e,p))
            from search_quality import record_run
            quality_updates=record_run(c,statuses,records,known_ids)
            body,counts,outcome=report(run_id,kind,statuses,records,events)
            counts['search_quality_updates']=quality_updates
            from daily_reporting import funnel
            counts['funnel']=funnel(statuses,records)
            from recovery import update_health,settings as recovery_settings,format_health
            health_events=update_health(c,statuses,recovery_settings())
            counts['source_health_events']=health_events
            lifecycle= format_health(health_events)
            if lifecycle: body+='\n\n'+lifecycle
            usage_after=resource_snapshot()
            counts['runtime']={'duration_seconds':round(time.monotonic()-tick,3),'cpu_seconds':round((usage_after['cpu_usage_usec']-usage_before['cpu_usage_usec'])/1e6,3) if usage_after['cpu_usage_usec'] is not None and usage_before['cpu_usage_usec'] is not None else None,'memory_after_bytes':usage_after['memory.current'],'container_lifetime_peak_memory_bytes':usage_after['memory.peak'],'pids_after':usage_after['pids.current']}
            counts['marketplaces']={name:{'observations':sum(r['id'].startswith(name+':') for r in records),'new_candidates':sum(r['id'].startswith(name+':') and e.startswith('NEW_') for r,e,p in events)} for name in ('vinted','skelbiu')}
            c.execute('INSERT INTO search_runs VALUES(?,?,?,?,?,?,?,?,?)',(run_id,start,now(),kind,slot,outcome,json.dumps(counts),json.dumps(statuses),body))
            from notifications import notification_body
            outgoing=notification_body(body,[(with_skyzone_store_price(c,r),event,old) for r,event,old in events]) if events or not lifecycle or os.getenv('NOTIFY_MODE')=='every_check' else lifecycle
            if events and lifecycle and os.getenv('NOTIFY_MODE')!='deals_only': outgoing+='\n\n'+lifecycle
            c.execute('INSERT INTO outbox(id,body,state) VALUES(?,?,?)',(run_id,outgoing,'PENDING' if should_notify(events) or (health_events and os.getenv('NOTIFY_MODE')!='deals_only') else 'LOCAL_ONLY'))
        for p in files:
            target=ROOT/'processed'/f'{run_id}-{p.name}'; target.parent.mkdir(exist_ok=True); p.rename(target)
        flush(c)
        print(body,flush=True)
        result = {'run_id': run_id, 'outcome': outcome}
        if kind == 'manual':
            matches = menu_matches(c)
            result.update(
                new_candidates=sum(m['new_candidates'] for m in counts['marketplaces'].values()),
                recent_matches=len(matches),
                confirmed_available=sum(r['availability'] == 'AVAILABLE_CONFIRMED' for r in matches),
            )
        c.close()
        return result

def daily_summary(c,slot,preview=False):
    if not preview and os.getenv('NOTIFY_MODE','deals_and_daily')=='deals_only': return {'state':'DISABLED'}
    key='daily-summary:'+slot.isoformat()
    if not preview and c.execute('SELECT 1 FROM search_runs WHERE slot=?',(key,)).fetchone(): return {'state':'ALREADY_COMPLETED'}
    end=slot.astimezone(UTC)
    previous_date=slot.astimezone(zone()).date()-timedelta(days=1)
    h,m=map(int,os.getenv('DAILY_REPORT_TIME','19:00').split(':'))
    start=datetime(previous_date.year,previous_date.month,previous_date.day,h,m,tzinfo=zone()).astimezone(UTC)
    runs=c.execute("SELECT * FROM search_runs WHERE kind IN ('manual','scheduled','recovery') AND completed>=? AND completed<? ORDER BY completed",(start.isoformat(),end.isoformat())).fetchall()
    run_ids={r['id'] for r in runs}
    alerts=[dict(r) for r in c.execute('SELECT * FROM alerts_sent') if r['run_id'] in run_ids]
    # Snapshot at the window boundary, so a late summary/preview cannot count later evidence.
    matches=[json.loads(r[0]) for r in c.execute(
        """SELECT body FROM (
            SELECT body, ROW_NUMBER() OVER (
                PARTITION BY listing_id ORDER BY utc_instant(observed_at) DESC, id DESC
            ) AS position
            FROM listing_observations WHERE utc_instant(observed_at) < ?
        ) WHERE position=1""", (utc_instant(end.isoformat()),))]
    matches=[r for r in matches if (os.getenv('CHECK_SOURCE','all')=='all' or r['id'].startswith(os.environ['CHECK_SOURCE']+':')) and in_buyer_scope(r) and r['classification']!='REJECTED' and r['availability'] not in DEAD]
    matches.sort(key=rank)
    sources=json.loads(runs[-1]['sources'] or '[]') if runs else []
    from daily_reporting import build
    body,counts,outcome=build(c,slot,start,end,runs,matches,alerts,lambda r:confirmed(r,at=end))
    if preview: return {'body':body,'counts':counts,'outcome':outcome}
    run_id=str(uuid.uuid4())
    stamp=now()
    with c:
        c.execute('INSERT INTO search_runs VALUES(?,?,?,?,?,?,?,?,?)',(run_id,stamp,stamp,'daily_summary',key,outcome,json.dumps(counts),json.dumps(sources),body))
        c.execute('INSERT INTO outbox(id,body,state) VALUES(?,?,?)',(run_id,body,'PENDING'))
    flush(c)
    print(body,flush=True)
    return {'run_id':run_id}

def backup(c):
    dest=Path(os.getenv('BACKUP_DIR','/backups')); dest.mkdir(parents=True,exist_ok=True)
    p=dest/('watcher-'+datetime.now(UTC).strftime('%Y%m%dT%H%M%S')+'.sqlite')
    target=sqlite3.connect(p); c.backup(target); result=target.execute('PRAGMA integrity_check').fetchone()[0]; target.close()
    if result!='ok': raise RuntimeError('Backup integrity failed')
    cutoff=time.time()-int(os.getenv('RETENTION_DAYS','180'))*86400
    for f in dest.glob('watcher-*.sqlite'):
        if f.stat().st_mtime<cutoff: f.unlink()
    return str(p)

def watchlist(c,source='all'):
    from detail_policy import last_attempt
    result=[]
    for row in c.execute('SELECT current_json FROM listings'):
        from detail_policy import with_history
        r=with_history(c,json.loads(row[0]));market=r['id'].split(':')[0]
        if source!='all' and market!=source: continue
        policy=product_assessment(r)
        if policy['deal_state'] not in WATCH_STATES or r['availability'] in DEAD: continue
        if (not is_goggles(r) and (r.get('ram_gb') is None or r['ram_gb']<__import__('cpu_policy').minimum_ram())) or r['classification'] not in {'VERIFIED_MATCH','LIKELY_MATCH_UNVERIFIED'}: continue
        cfgpath=Path('/config')/('browser.json' if market=='vinted' else 'skelbiu.json')
        cfg=json.loads(cfgpath.read_text()) if cfgpath.exists() else {}
        last=last_attempt(c,r)
        result.append(dict(id=r['id'],url=r['url'],cpu=r['cpu'],ram_gb=r['ram_gb'],asking_eur=r['asking_eur'],cpu_max_asking_eur=policy['cpu_max_asking_eur'],product_type=r.get('product_type','mini_pc'),goggles_model=r.get('goggles_model'),product_max_asking_eur=policy.get('product_max_asking_eur'),above_target_eur=round(-policy['below_target_eur'],2),last_detail_attempt=last.isoformat() if last else None,detail_eligible_after=(last+timedelta(hours=max(1,float(cfg.get('above_target_recheck_hours',6))))).isoformat() if last else None))
    return sorted(result,key=lambda r:r['above_target_eur'])

def status(c):
    matches=[json.loads(r[0]) for r in c.execute('SELECT current_json FROM listings')]
    return dict(failure_watch={row[0].split(':',1)[1]:json.loads(row[1]) for row in c.execute("SELECT key,value FROM app_settings WHERE key LIKE 'failure_watch:%'")},watchlist_count=len(watchlist(c)),database_health=c.execute('PRAGMA quick_check').fetchone()[0],next_scheduled=next_run().isoformat(),last_scheduled=dict(r) if (r:=c.execute("SELECT id,started,completed,outcome,slot FROM search_runs WHERE kind='scheduled' ORDER BY started DESC LIMIT 1").fetchone()) else None,last_run=dict(r) if (r:=c.execute('SELECT id,started,completed,outcome FROM search_runs ORDER BY started DESC LIMIT 1').fetchone()) else None,sources=[dict(r) for r in c.execute('SELECT * FROM source_health')],last_telegram_report=dict(r) if (r:=c.execute("SELECT id FROM outbox WHERE state='DELIVERED' ORDER BY rowid DESC LIMIT 1").fetchone()) else None,outbox=[dict(r) for r in c.execute('SELECT id,state,attempts,error FROM outbox WHERE state="PENDING"')],notification_mode=os.getenv('NOTIFY_MODE','deals_and_daily'),telegram_enabled=envbool('ENABLE_TELEGRAM'),next_daily_report=None if os.getenv('NOTIFY_MODE')=='deals_only' else next_daily_report().isoformat(),confirmed_deals=sum(confirmed(r) for r in matches),unverified_candidates=sum(in_buyer_scope(r) and r['classification']!='REJECTED' and not confirmed(r) and r['availability'] not in DEAD for r in matches),monitoring=not (ROOT/'disabled').exists(),heartbeat=(ROOT/'heartbeat').read_text() if (ROOT/'heartbeat').exists() else None)

def recover_hourly_gap(c,cursor,at):
    if (ROOT/'disabled').exists():
        return at
    if os.getenv('SCHEDULE','hourly').lower() not in ('hourly','half_hourly'): return cursor
    first=next_run(cursor)
    if first.astimezone(UTC)>at: return cursor
    following=next_run(first.astimezone(UTC))
    if following.astimezone(UTC)>at: return cursor
    count=0; slot=first
    while slot.astimezone(UTC)<=at:
        count+=1; last=slot; slot=next_run(slot.astimezone(UTC))
    recovery={'from':cursor.isoformat(),'to':at.isoformat(),'missed_checks':count,'first_slot':first.isoformat(),'last_slot':last.isoformat(),'policy':'One fresh recovery check; missed scheduled browser checks are not replayed individually'}
    with c: c.execute("INSERT OR REPLACE INTO app_settings VALUES('last_schedule_recovery',?)",(json.dumps(recovery),))
    # Catch up at most the latest missed daily summary, then one fresh scan.
    summary=next_daily_report(cursor); latest=None
    while summary.astimezone(UTC)<=at:
        latest=summary; summary=next_daily_report(summary.astimezone(UTC))
    if latest: daily_summary(c,latest)
    (ROOT/'heartbeat').write_text(now())
    result=check('recovery')
    if result.get('state')=='BUSY': return cursor
    with c: c.execute("INSERT OR REPLACE INTO app_settings VALUES('scheduler_cursor',?)",(at.isoformat(),))
    print(json.dumps({'event':'missed_checks_coalesced',**recovery}),flush=True)
    return at

def menu_connection():
    path=Path(os.getenv('DATABASE_PATH', str(ROOT/'watcher.sqlite'))).resolve()
    c=sqlite3.connect(path.as_uri()+'?mode=rw', uri=True, timeout=5)
    c.row_factory=sqlite3.Row
    return c

def menu_reply(c, command):
    token=tracking.CURRENT.set(tracking.load(c))
    try:return _menu_reply(c, command)
    finally:tracking.CURRENT.reset(token)

def _menu_reply(c, command):
    command, _, argument=command.partition(' ')
    if command in {'tracking','settings','add','remove'}:
        return tracking.edit(c,command,argument) if argument and command!='tracking' else tracking.view(tracking.current())
    from notifications import compact_alert
    from telegram_menu import COMMANDS
    if command in {'start','help'}:
        return 'Watcher menu\n'+'\n'.join('/'+key+' — '+value for key,value in COMMANDS.items())
    if command=='status':
        row=c.execute("SELECT completed,outcome FROM search_runs WHERE kind IN ('scheduled','manual','recovery') ORDER BY completed DESC LIMIT 1").fetchone()
        last=(datetime.fromisoformat(row['completed']).astimezone(zone()).isoformat(timespec='minutes')+' · '+row['outcome']) if row else 'No checks yet'
        return ('Watcher: '+('paused' if (ROOT/'disabled').exists() else 'enabled')+
                '\nLast check: '+last+'\nNext scheduled: '+next_run().isoformat(timespec='minutes'))
    results = [
        compact_alert(with_skyzone_store_price(c,r), 'LISTED').replace(' · New · ', ' · ')
        for r in menu_matches(c, command, limit=5)
    ]
    return '\n\n'.join(results) if results else 'No recent matching items in this category.'


def with_skyzone_store_price(c, record):
    from notifications import skyzone_store_price

    usd = skyzone_store_price(record) if is_goggles(record) else None
    if usd is None:
        return record
    amount, _ = eur(c, usd, 'USD')
    return dict(record, skyzone_store_eur=amount)


def menu_matches(c, command='matches', limit=None):
    now_at=datetime.now(UTC)
    results=[]
    for row in c.execute('SELECT current_json FROM listings ORDER BY last_seen DESC,id'):
        r=json.loads(row[0]); goggles=is_goggles(r)
        if not tracking.enabled(r):continue
        if (command=='pcs' and r.get('product_type','mini_pc')!='mini_pc') or (command=='goggles' and not goggles):continue
        if not in_buyer_scope(r) or r.get('availability') in DEAD:continue
        if not evidence_fresh(evidence_stamp(r,'specs'),now_at):continue
        if product_assessment(r)['deal_state'] not in DEAL_STATES:continue
        if not evidence_fresh(evidence_stamp(r,'availability'),now_at):r['availability']='UNKNOWN'
        results.append(r)
        if len(results) == limit: break
    return results

def daemon():
    # One scheduler leader per persistent state volume, even if a second container is started.
    leader=(ROOT/'scheduler.lock').open('a'); fcntl.flock(leader,fcntl.LOCK_EX|fcntl.LOCK_NB)
    c=db(); previous=c.execute("SELECT value FROM app_settings WHERE key='scheduler_cursor'").fetchone()
    cursor=datetime.fromisoformat(previous[0]) if previous else datetime.now(UTC)
    print(json.dumps({'event':'scheduler_start','cursor':cursor.isoformat(),'recovery':'missed scheduled checks coalesced; daily reports deduplicated; older gaps recorded'}),flush=True)
    if cursor<datetime.now(UTC)-timedelta(days=7):
        c.execute("INSERT OR REPLACE INTO app_settings VALUES('older_missed_gap',?)",(json.dumps({'from':cursor.isoformat(),'to':now()}),)); c.commit(); cursor=datetime.now(UTC)-timedelta(days=7)
    cursor=recover_hourly_gap(c,cursor,datetime.now(UTC))
    from threading import Thread
    from telegram_menu import worker
    Thread(target=worker, args=(menu_connection, menu_reply, check), daemon=True).start()
    maintenance=None
    while True:
        at=datetime.now(UTC); (ROOT/'heartbeat').write_text(at.isoformat())
        if not (ROOT/'disabled').exists():
            due,check_due,summary_due=next_event(cursor)
            if due.astimezone(UTC)<=at:
                try:
                    if summary_due: daily_summary(c,due)
                    result=check('scheduled',due.isoformat()) if check_due else {'state':'SUMMARY_COMPLETED'}
                    if result.get('state')!='BUSY':
                        cursor=due.astimezone(UTC)
                        c.execute("INSERT OR REPLACE INTO app_settings VALUES('scheduler_cursor',?)",(cursor.isoformat(),)); c.commit()
                except Exception as e: print(json.dumps({'event':'run_failed','error':type(e).__name__}),flush=True)
            else:
                cursor=at; c.execute("INSERT OR REPLACE INTO app_settings VALUES('scheduler_cursor',?)",(cursor.isoformat(),)); c.commit()
        else:
            cursor=at; c.execute("INSERT OR REPLACE INTO app_settings VALUES('scheduler_cursor',?)",(cursor.isoformat(),)); c.commit()
        try:
            flush(c)
            if maintenance!=at.date():
                print(json.dumps({'backup':backup(c)}),flush=True)
                try: rates_refresh(c); health(c,'ecb','OK','Rates updated'); c.commit()
                except Exception as e: health(c,'ecb','FAILED',type(e).__name__); c.commit()
                from enhancements import cleanup
                print(json.dumps({'evidence_cleanup':cleanup(ROOT,c)}),flush=True)
                maintenance=at.date()
        except Exception as e: print(json.dumps({'event':'maintenance_failed','error':type(e).__name__}),flush=True)
        time.sleep(15)

def main():
    p=argparse.ArgumentParser(); p.add_argument('command',choices=['daemon','check','status','matches','reports','history','backup','rates','retry','enable','disable','browser-resume','health','verification-template','cleanup','watchlist','search-stats','preview-daily','goggles']); p.add_argument('--source',choices=['all','vinted','skelbiu'],default='all'); p.add_argument('--id'); p.add_argument('--at',help='Timezone-aware daily preview boundary'); p.add_argument('--dry-run',action='store_true'); args=p.parse_args(); os.environ['CHECK_SOURCE']=args.source
    if args.dry_run:
        if args.command!='check': p.error('--dry-run only applies to check')
        with tempfile.TemporaryDirectory() as tmp:
            global ROOT
            ROOT=Path(tmp); (ROOT/'inbox').mkdir()
            os.environ['DATABASE_PATH']=str(ROOT/'dryrun.sqlite'); os.environ['ENABLE_TELEGRAM']='false'; os.environ['BRAVE_STORAGE_LICENSE_CONFIRMED']='false'; os.environ['ENABLE_AUTHORIZED_DIRECT_CHECKS']='false'
            check('dry-run')
        return
    if args.command == 'daemon':
        daemon()
        return
    if args.command == 'check':
        if check().get('state') == 'BUSY':
            p.exit(2, 'Watcher check is busy. Another scheduled or manual check holds the execution lock.\n')
        return
    c=db()
    if args.command=='status': print(json.dumps(status(c),indent=2))
    elif args.command in {'matches','goggles'}:
        tracking.CURRENT.set(tracking.load(c))
        matches=[json.loads(r[0]) for r in c.execute('SELECT current_json FROM listings')]
        matches=[r for r in matches if (os.getenv('CHECK_SOURCE','all')=='all' or r['id'].startswith(os.environ['CHECK_SOURCE']+':')) and in_buyer_scope(r) and r['classification']!='REJECTED' and r['availability'] not in DEAD]
        matches=[r for r in matches if r.get('product_type') != tracking.CUSTOM or tracking.enabled(r)]
        if args.command=='goggles': matches=[r for r in matches if is_goggles(r)]
        matches.sort(key=rank)
        print(json.dumps(matches,indent=2))
    elif args.command=='watchlist': print(json.dumps(watchlist(c,args.source),indent=2))
    elif args.command=='preview-daily':
        slot=datetime.fromisoformat(args.at) if args.at else datetime.now(zone()).replace(hour=int(os.getenv('DAILY_REPORT_TIME','19:00').split(':')[0]),minute=int(os.getenv('DAILY_REPORT_TIME','19:00').split(':')[1]),second=0,microsecond=0)
        if slot.tzinfo is None: p.error('--at must include a UTC offset')
        print(daily_summary(c,slot,preview=True)['body'])
    elif args.command=='search-stats':
        from search_quality import statistics
        print(json.dumps(statistics(c,args.source),indent=2))
    elif args.command=='reports':
        for row in c.execute('SELECT report FROM search_runs ORDER BY started DESC LIMIT 5'): print(row[0]+'\n')
    elif args.command=='history': print(json.dumps([dict(r) for r in c.execute('SELECT * FROM price_history WHERE listing_id=? ORDER BY utc_instant(observed_at),id',(args.id,))],indent=2))
    elif args.command=='verification-template':
        from enhancements import verification_template
        row=c.execute('SELECT current_json FROM listings WHERE id=?',(args.id,)).fetchone()
        if row is None: p.error('Listing ID not found')
        print(json.dumps(verification_template(json.loads(row[0])),indent=2,ensure_ascii=False))
    elif args.command=='cleanup':
        from enhancements import cleanup
        print(json.dumps(cleanup(ROOT,c),indent=2))
    elif args.command=='backup': print(backup(c))
    elif args.command=='rates': rates_refresh(c)
    elif args.command=='retry':
        c.execute("UPDATE outbox SET attempts=0,next_attempt=0 WHERE state='PENDING'"); c.commit(); flush(c, part_limit=None)
    elif args.command=='disable': (ROOT/'disabled').touch()
    elif args.command=='browser-resume':
        if args.source in {'all','vinted'}: (ROOT/'browser-access-paused.json').unlink(missing_ok=True)
        if args.source in {'all','skelbiu'}: (ROOT/'skelbiu-access-paused.json').unlink(missing_ok=True)
    elif args.command=='enable': (ROOT/'disabled').unlink(missing_ok=True)
    elif args.command=='health':
        age=(datetime.now(UTC)-datetime.fromisoformat((ROOT/'heartbeat').read_text())).total_seconds()
        sys.exit(0 if age<600 and c.execute('PRAGMA quick_check').fetchone()[0]=='ok' else 1)
if __name__=='__main__': main()
