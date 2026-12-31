"""Explicitly authorized public-UI browser access, without sessions or bypasses.

Only rendered DOM is read. No API calls, cookie import, stealth, or CAPTCHA handling.
"""
import tracking
import json
import subprocess
import select
from contextlib import contextmanager
from decimal import Decimal
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

MARKETS=('lt','pl','fi','ee','de','fr','nl','lv','it','es','cz')
BLOCK_TEXT = re.compile(
    r'verify (?:that )?you are human|checking your browser|access denied|unusual (?:traffic|activity)'
    r'|(?:complete|solve|enter) (?:the |this )?captcha|^captcha[ \t]*$'
    r'|patvirtinkite.{0,30}(?:žmogus|robot)|too many requests|request (?:was )?blocked|you have been blocked',
    re.I | re.M,
)


def access_problem(status, text, url):
    if status == 429:
        return 'RATE_LIMIT'
    if status in (401, 403) or BLOCK_TEXT.search(text):
        return 'ACCESS_BLOCKED'
    if re.search(r'/(?:login|member/signup|auth)(?:/|$)', urlsplit(url).path):
        return 'LOGIN_REQUIRED'
    if status and status >= 500:
        return 'SEARCH_PROVIDER_FAILURE'
    if status and status >= 400:
        return 'SOURCE_UNAVAILABLE'
    return None


def same_vinted_item(requested, rendered):
    requested_url, rendered_url = urlsplit(requested), urlsplit(rendered)
    requested_host = (requested_url.hostname or '').removeprefix('www.')
    rendered_host = (rendered_url.hostname or '').removeprefix('www.')
    if rendered_url.scheme != 'https' or rendered_host != requested_host:
        return False
    item_path = re.compile(r'/items/(\d+)(?:-|/|$)')
    requested_item = item_path.match(requested_url.path)
    rendered_item = item_path.match(rendered_url.path)
    return bool(requested_item and rendered_item and requested_item[1] == rendered_item[1])


def missing_listing(status,text,url):
    """Only explicit missing-item HTTP responses retire a listing, never searches or blocks."""
    u=urlsplit(url)
    return (status in {404,410} and u.hostname in {'vinted.lt','www.vinted.lt'}
            and bool(re.match(r'/items/\d+(?:-|/|$)',u.path))
            and not (BLOCK_TEXT.search(text) or re.search(r'\bcaptcha\b', text, re.I))
            and bool(re.search(r'page not found|puslapis nerastas|skelbimas pašalintas|item (?:not found|removed)|listing (?:not found|removed)',text,re.I)))

def removed_record(record,text):
    result=dict(record)
    result.update(availability='REMOVED',source='authorized_browser_detail',observed_at=datetime.now(timezone.utc).isoformat(),
                  evidence_source=record['url']+' (HTTP 404/410 with rendered not-found page)',
                  availability_evidence='Explicit missing listing HTTP response and page text',
                  specs_observed_at=record.get('specs_observed_at') or record.get('observed_at'))
    return result

PRICE_SPACE = r'[ \t\u00a0\u202f]'
PRICE_CURRENCIES = {'€':'EUR','eur':'EUR','pln':'PLN','zł':'PLN','czk':'CZK','kč':'CZK'}
PRICE_CURRENCY = '(?:' + '|'.join(PRICE_CURRENCIES) + ')'
PRICE_TOKEN = rf'(?:[-+−]{PRICE_SPACE}*)?[0-9][0-9., \t\u00a0\u202f]*'
PRICE_PAIR = re.compile(
    rf'(?<![\w.,+−-])(?P<sign>[-+−]?){PRICE_SPACE}*(?P<prefix>{PRICE_CURRENCY}){PRICE_SPACE}*(?P<after>{PRICE_TOKEN})(?![\w.,])'
    rf'|(?<![\w.,+−-])(?P<before>{PRICE_TOKEN})(?P<suffix>{PRICE_CURRENCY})(?!\w)',
    re.I,
)


def price_from_text(text):
    """Read one complete currency amount without joining numbers across lines."""
    hits = {}
    for match in PRICE_PAIR.finditer(text):
        amount = (match['after'] or match['before']).strip()
        if match['sign'] or amount.startswith(('-', '+', '−')):
            return None, None
        if re.fullmatch(r'[0-9]+(?:[.,][0-9]{1,2})?', amount):
            value = amount.replace(',', '.')
        elif re.fullmatch(rf'[0-9]{{1,3}}(?:{PRICE_SPACE}+[0-9]{{3}})+(?:[.,][0-9]{{1,2}})?', amount):
            value = re.sub(PRICE_SPACE, '', amount).replace(',', '.')
        elif re.fullmatch(r'[0-9]{1,3}(?:,[0-9]{3})+\.[0-9]{1,2}|[0-9]{1,3}(?:,[0-9]{3}){2,}', amount):
            value = amount.replace(',', '')
        elif re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,2}|[0-9]{1,3}(?:\.[0-9]{3}){2,}', amount):
            value = amount.replace('.', '').replace(',', '.')
        else:
            return None, None
        currency = PRICE_CURRENCIES[(match['prefix'] or match['suffix']).lower()]
        hits.setdefault((Decimal(value), currency), (value, currency))
    return next(iter(hits.values())) if len(hits) == 1 else (None, None)


def candidate_hint(title):
    from product_policy import candidate as goggles_candidate,parse as goggles_parse,settings as product_settings
    if goggles_candidate(title):return product_settings().get('enabled') and tracking.current()['skyzone'] and goggles_parse(title)['classification']!='REJECTED'
    if tracking.mobula_model(title):
        return tracking.current().get('mobula', True) and tracking.mobula_candidate(title)
    if tracking.term_match(title):return True
    if tracking.BATTERY_TERM in tracking.current()['terms'] and tracking.battery_candidate(title):return True
    if not tracking.current()['pcs']:return False
    return pc_candidate_hint(title)

def pc_candidate_hint(title):
    t=title.lower()
    from cpu_policy import parse
    cpu,_,_=parse(title)
    if re.search(r'\b(laptop|notebook|ideapad|gemibook|chromebook|macbook|vivobook|thinkpad|ideapad|aspire|latitude|elitebook|probook|netbook|portable|nokia|oneplus|smartfon|smartphone|nolan|helmet|kask|buty|quechua|bluesound|gps|charger|ladegerät|chargeur)\b',t): return False
    if re.search(r'\b(ram module|sodimm|motininė|motherboard|tv box|korpusas|docking|stotelė)\b',t): return False
    if cpu and re.search(r'\b(mini|nuc|tiny|micro)\b',t): return True
    if re.search(r'\b(beelink|gmktec|acemagic|minisforum|trigkey|nipogi|firebat|bmax|morefine|topton|kingnovy|larkbox|nucbox)\b',t): return True
    if re.search(r'(?:samsung\s+n150|lenovo\s+3000)',t): return False
    if re.search(r'\bmini[ -]?(pc|computer|komputer|kompiuter(?:is|iai|io|į)|rechner|ordinateur)\b',t): return True
    return bool(re.search(r'\bn[ -]?(100|97|150)\b',t) and re.search(r'\b(pc|computer|komputer|rechner|ordinateur|ram|intel|(?:12|16|20|24|32|48|64|96|128)\s*gb)\b',t))

def candidate_card_title(card):
    """Use a missing title's public URL slug only to decide whether to inspect."""
    title = re.split(r', (?:Brand|Prekių ženklas|Prekės ženklas|Marke|Marque|Marka|Merk|Marca):', card['title'])[0].strip()
    if title:
        return (title, False) if candidate_hint(title) else None
    item = re.fullmatch(r'/items/(\d+)-([^/]+)/?', urlsplit(card['url']).path)
    if item and candidate_hint(unquote(item[2]).replace('-', ' ')):
        return (f'Vinted listing {item[1]}', True)
    return None


def listing_section(text,title):
    start=text.find(title)
    if start<0: return ''
    text=text[start+len(title):]
    end=re.search(r'(?im)^(Siuntimas|Shipping|Wysyłka|Versand|Livraison|Spedizione|Envío|Verzending|Doprava|Nario prekės|Member.s items|Panašios prekės)\s*$',text)
    return text[:end.start()] if end else ''

def availability(text,buy_enabled=False):
    # Explicit labels only; no inference from a page merely loading.
    for pattern,state in [(r'^(?:(?:item|artikel|articolo|artículo|article|przedmiot|prekė)\s+)?(sold|parduota|sprzedane|verkauft|vendu|venduto|vendido|verkocht|prodáno)(?:\s+(?:item|artikel|articolo|artículo|article))?[.!]?$', 'SOLD'),(r'^(reserved|rezervuota|zarezerwowane|reserviert|réservé|gereserveerd|riservato|reservado|rezervováno)[.!]?$', 'RESERVED'),(r'^(purchase in progress|pirkimas vykdomas)$','PURCHASE_IN_PROGRESS')]:
        if any(re.match(pattern,line.strip(),re.I) for line in text.splitlines()): return state
    return 'AVAILABLE_CONFIRMED' if buy_enabled else 'UNKNOWN'

RELATED_ITEMS = re.compile(r"(?im)^(?:Member.s items|Similar items|Nario prekės|Panašios prekės)\s*$")
BUY_BUTTON = re.compile(r'^(Buy now|Pirkti|Kup teraz|Acheter|Kaufen|Comprar|Acquista|Kopen|Koupit)$', re.I)


def listing_context(text, title):
    """Exclude the member's other listings and recommendations."""
    heading = re.search(rf'(?m)^\s*{re.escape(title)}\s*$', text) if title else None
    if not heading:
        return ''
    boundary = RELATED_ITEMS.search(text, heading.end())
    return text[:boundary.start()] if boundary else text


def listing_availability(text, title, description, buy_enabled):
    context = listing_context(text, title)
    if description:
        context = context.replace(description, '', 1)
    buy_is_in_listing = buy_enabled and any(BUY_BUTTON.fullmatch(line.strip()) for line in context.splitlines())
    return availability(context, buy_is_in_listing)


def empty_search(text):
    return bool(re.search(r'no (?:items|results) found|nerasta (?:prekių|rezultatų)|prekių nerasta|nieko neradome|brak wyników|nie znaleziono',text,re.I))

def source_config(path):
    defaults={'markets':['lt'],'queries':['N100','N97','N150'],'max_details':12,'pause_seconds':3,'run_timeout_seconds':480}
    if path.exists(): defaults.update(json.loads(path.read_text()))
    if not defaults['markets'] or any(m not in MARKETS for m in defaults['markets']): raise ValueError('Unsupported browser market')
    if os.getenv('BUYER_MARKET'): defaults['markets']=[os.environ['BUYER_MARKET'].lower()]
    if not 1<=len(defaults['queries'])<=12: raise ValueError('Use 1–12 browser queries')
    if not 0<=int(defaults['max_details'])<=30: raise ValueError('max_details must be between 0 and 30')
    defaults['pause_seconds']=max(2,float(defaults['pause_seconds']))
    defaults['run_timeout_seconds']=min(900,max(30,float(defaults['run_timeout_seconds'])))
    return defaults

@contextmanager
def display():
    if os.getenv('DISPLAY'):
        yield
        return
    proc=subprocess.Popen(['Xvfb','-displayfd','1','-screen','0','1280x900x24','-nolisten','tcp'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
    try:
        if not select.select([proc.stdout],[],[],10)[0]: raise RuntimeError('Virtual display failed to start')
        number=proc.stdout.readline().strip()
        if not number.isdigit(): raise RuntimeError('Invalid virtual display response')
        os.environ['DISPLAY']=':'+number
        yield
    finally:
        os.environ.pop('DISPLAY',None)
        proc.terminate()
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired: proc.kill(); proc.wait()

def collect(root,normalize,c,config_dir=Path('/config')):
    statuses=[]; records={}; raws={}
    authorization=config_dir/'direct-authorization.json'
    if not authorization.exists(): return [],[{'source':'authorized_browser','state':'UNAVAILABLE','error':'Explicit authorization record missing'}]
    from detail_policy import previous, plan, mark_attempt
    tracked=previous(c,'vinted') if c is not None else {}
    cfg=source_config(config_dir/'browser.json')
    from cpu_policy import policies
    from search_quality import choose_terms
    rotating=cfg.get('rotating_queries',['mini PC','Beelink','GMKtec','Minisforum','NiPoGi','mini kompiuteris','ACEMAGIC']+[cpu for cpu in policies() if cpu not in cfg['queries']])
    gate=root/'browser-access-paused.json'
    if gate.exists(): return [],[{'source':'authorized_browser','state':'ACCESS_BLOCKED','error':'Browser paused after access challenge; inspect browser-evidence and use browser-resume after resolving authorization/access'}]
    cfg['queries']=list(dict.fromkeys(cfg['queries']+choose_terms(c,'vinted',rotating,1,cfg,'vinted_rotation')))
    from product_policy import search_terms
    cfg['queries']=search_terms(cfg['queries'],config_dir)
    from playwright.sync_api import sync_playwright
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')
    evidence=root/'browser-evidence'/stamp; evidence.mkdir(parents=True,exist_ok=True)
    started=time.monotonic(); seen=set(); detail_count=0; active_search_term=None; query_tick=started
    def save(page,name,text):
        (evidence/(name+'.txt')).write_text(text)
        try:
            if name.startswith('item-') and page.locator('h1').count(): page.locator('h1').first.scroll_into_view_if_needed(timeout=remaining_ms(deadline,3000))
            page.screenshot(path=str(evidence/(name+'.png')),full_page=False,timeout=remaining_ms(deadline,10000))
        except Exception: pass
    from recovery import BLOCKED, fetch, settings as recovery_settings, remaining_ms, RunBudgetExceeded, transient
    recovery_cfg=recovery_settings(config_dir);deadline=started+cfg['run_timeout_seconds'];retry_events=[];successful_details=[];active_url=None;last_missing=False
    def restart_browser():
        nonlocal browser,page
        try: browser.close()
        except Exception: pass
        browser=p.chromium.launch(headless=False,executable_path=os.getenv('BROWSER_EXECUTABLE'));page=browser.new_page()
    def navigate(_page,url,name):
        nonlocal active_url,last_missing
        active_url=url;last_missing=False
        def operation():
            response=page.goto(url,wait_until='domcontentloaded',timeout=remaining_ms(deadline,40000))
            http_problem=access_problem(response.status if response else None,'',page.url)
            if response and response.status in {404,410}:
                missing_text=page.locator('body').inner_text(timeout=remaining_ms(deadline,10000))
                http_problem = access_problem(response.status, missing_text, page.url)
                if http_problem not in BLOCKED and same_vinted_item(url, page.url) and missing_listing(response.status,missing_text,page.url):
                    return {'problem':None,'text':missing_text,'listing_missing':True}
                return {'problem':http_problem, 'text':missing_text}
            if http_problem in {'ACCESS_BLOCKED','RATE_LIMIT','LOGIN_REQUIRED','SOURCE_UNAVAILABLE'}:return {'problem':http_problem,'text':'HTTP access restriction or unavailable response; no listing evidence inferred'}
            if deadline-time.monotonic()<2.5:raise RunBudgetExceeded('Browser run time budget exhausted')
            page.wait_for_timeout(2500)
            text=page.locator('body').inner_text(timeout=remaining_ms(deadline,10000))
            status=response.status if response else None
            problem=access_problem(status,text,page.url)
            frames=page.locator('iframe[src*="captcha"], iframe[title*="challenge" i]')
            if any(frames.nth(i).is_visible() for i in range(frames.count())):problem='ACCESS_BLOCKED'
            return {'problem':problem,'text':text}
        result=fetch(operation,deadline,recovery_cfg,restart_browser,retry_events)
        text=result['text'];problem=result['problem'];last_missing=result.get('listing_missing',False)
        save(page,name,text)
        if problem:
            if problem in BLOCKED:
                gate.write_text(json.dumps({'at':stamp,'url':url,'state':problem,'evidence':str(evidence)}))
            statuses.append({'source':'authorized_browser','query':url,'state':problem,'error':'HTTP/access failure after permitted recovery; no bypass attempted'})
            return None
        return text
    def read_detail(page,raw,record,text):
        h1 = page.locator('h1')
        title = h1.first.inner_text().strip() if h1.count() else ''
        if not title or not listing_context(text, title):
            statuses.append(dict(source='authorized_browser', state='PARSING_FAILURE', query=raw['url'], error='Listing title missing from rendered details'))
            return None
        description=''
        for selector in ('[class*="item-description__text"]','[class*="item-description"]','[data-testid="item-description"]','[data-testid="item-description-text"]','[itemprop="description"]'):
            loc=page.locator(selector)
            if loc.count(): description=loc.first.inner_text(); break
        rendered_description = description
        if not description: description=listing_section(text,title)
        price,currency=None,None
        for selector in ('[data-testid="item-price"]','[data-testid="item-price-text"]','[itemprop="price"]'):
            loc=page.locator(selector)
            if loc.count(): price,currency=price_from_text(loc.first.inner_text())
            if price is not None: break
        # Do not read the whole page as specs or price: related products can contaminate it.
        buy = page.get_by_role('button', name=BUY_BUTTON)
        buy_enabled = any(buy.nth(i).is_visible() and buy.nth(i).is_enabled() for i in range(buy.count()))
        state = listing_availability(text, title, rendered_description, buy_enabled)
        state_evidence = None
        if state == 'AVAILABLE_CONFIRMED':
            state_evidence = 'Rendered enabled purchase button'
        elif state != 'UNKNOWN':
            state_evidence = 'Rendered explicit listing state label'
        raw.update(title=title, description=description, availability=state, availability_evidence=state_evidence,
                   details_confirmed=True, evidence_source=raw['url']+' (rendered listing details)')
        if price is not None: raw.update(price=price,currency=currency)
        from enhancements import fee_evidence
        costs,notes=fee_evidence(listing_section(text,title)+'\n'+listing_context(text,title),raw.get('price') if raw.get('currency')=='EUR' else None,raw['url'],datetime.now(timezone.utc).isoformat())
        raw['costs']=costs
        detail=normalize(c,raw,'authorized_browser_detail')
        detail['delivery_notes']=notes
        if detail.get('details_confirmed'): successful_details.append(detail['id'])
        return detail
    with display(), sync_playwright() as p:
        browser=p.chromium.launch(headless=False,executable_path=__import__('os').getenv('BROWSER_EXECUTABLE'))
        page=browser.new_page()
        try:
            for market in cfg['markets']:
                for query in cfg['queries']:
                    active_search_term=query;query_tick=time.monotonic();query_ids=set();query_raw_ids=set();duplicate_count=0
                    if time.monotonic()-started>cfg['run_timeout_seconds']:
                        statuses.append({'source':'authorized_browser','state':'PARTIAL_CHECK','error':'Bounded run time exhausted'}); return list(records.values()),statuses
                    url='https://www.vinted.'+market+'/catalog?'+urlencode({'search_text':query,'order':'newest_first'})
                    text=navigate(page,url,market+'-'+re.sub(r'\W','_',query))
                    if text is None:
                        statuses[-1].update(marketplace='vinted',search_term=query,duration_seconds=round(time.monotonic()-query_tick,3))
                        return list(records.values()),statuses
                    # Dismiss only an ordinary cookie-consent dialog if present.
                    for label in ('Reject all','Reject optional cookies','Atmesti visus','Tik būtini slapukai','Palikti būtinuosius','Pasirinkti būtinuosius','Nur notwendige Cookies','Tout refuser','Odrzuć wszystkie'):
                        button=page.get_by_role('button',name=label,exact=True)
                        if button.count() and button.first.is_visible():
                            try: button.first.click(timeout=3000)
                            except Exception: pass  # Consent UI may be obscured; rendered cards remain readable.
                            break
                    page.wait_for_timeout(1000)
                    cards=page.locator('a[href*="/items/"][data-testid$="--overlay-link"]').evaluate_all("""els=>els.map(e=>{const card=e.closest('[data-testid^="product-item-id-"][class*="new-item-box__container"]'); return {url:e.href,title:e.getAttribute('title')||e.getAttribute('aria-label')||e.innerText,price:card?.querySelector('[data-testid$="--price-text"]')?.innerText||'',card:card?.innerText||''};})""")
                    from enhancements import page_link
                    pages_checked=1
                    if not tracking.extra_whoop_query(query) and int(cfg.get('max_search_pages',1))>=2 and deadline-time.monotonic()>75:
                        extra=page_link(page,url)
                        if extra:
                            time.sleep(cfg['pause_seconds'])
                            extra_text=navigate(page,extra,market+'-'+re.sub(r'\W','_',query)+'-page2')
                            if extra_text is None:
                                if statuses[-1]['state'] in BLOCKED:return list(records.values()),statuses
                            else:
                                first_cards=cards
                                cards=page.locator('a[href*="/items/"][data-testid$="--overlay-link"]').evaluate_all("""els=>els.map(e=>{const card=e.closest('[data-testid^="product-item-id-"][class*="new-item-box__container"]'); return {url:e.href,title:e.getAttribute('title')||e.getAttribute('aria-label')||e.innerText,price:card?.querySelector('[data-testid$="--price-text"]')?.innerText||'',card:card?.innerText||''};})""")
                                cards=first_cards+cards;pages_checked=2
                    (evidence/(market+'-'+re.sub(r'\W','_',query)+'-cards.json')).write_text(json.dumps(cards,ensure_ascii=False,indent=2))
                    valid=[]
                    for card in cards:
                        u=urlsplit(card['url'])
                        if u.hostname not in ('www.vinted.'+market,'vinted.'+market) or not re.match(r'/items/\d+',u.path): continue
                        ident=re.match(r'/items/(\d+)',u.path)[1]
                        query_raw_ids.add(ident)
                        duplicate_count += ident in seen
                        seen.add(ident)
                        listing_key = 'vinted:' + ident
                        old_card = raws.get(listing_key)
                        if old_card:
                            query_ids.add(listing_key)
                            if not old_card['slug_hint']:
                                continue
                        candidate = candidate_card_title(card)
                        if candidate is None:
                            continue
                        title, slug_hint = candidate
                        if old_card and slug_hint:
                            continue
                        price, currency = price_from_text(card['price'])
                        raw={'url':card['url'],'title':title,'country':market.upper(),'price':price,'currency':currency or 'EUR','description':'','evidence_source':url+' (public rendered search card)', 'slug_hint':slug_hint}
                        try: record=normalize(c,raw,'authorized_browser_card')
                        except ValueError: continue
                        records[record['id']] = record
                        raws[record['id']] = raw
                        if not old_card:
                            valid.append((raw,record))
                        query_ids.add(record['id'])
                    status='AUTHORIZED_BROWSER_CHECK' if cards else 'NO_USABLE_RESULTS' if empty_search(text) else 'PARSING_FAILURE'
                    statuses.append({'source':'authorized_browser','query':url,'state':status,'count':len(valid),'marketplace':'vinted','search_term':query,'raw_count':len(query_raw_ids),'duplicate_count':duplicate_count,'listing_ids':sorted(query_ids),'duration_seconds':round(time.monotonic()-query_tick,3),'pages':pages_checked,'coverage':f'Up to {pages_checked} newest-first result pages; checkout delivery unverified','evidence':str(evidence)})
                    time.sleep(cfg['pause_seconds'])
            active_search_term=None
            if os.getenv('BUYER_MARKET'):
                tracked={k:r for k,r in tracked.items() if (urlsplit(r['url']).hostname or '').removeprefix('www.')=='vinted.'+os.environ['BUYER_MARKET'].lower()}
            selected,metrics=plan(c,records,tracked,cfg)
            for record in selected:
                if time.monotonic()-started>cfg['run_timeout_seconds']:
                    statuses.append({'source':'authorized_browser','state':'PARTIAL_CHECK','error':'Detail time budget exhausted'});break
                mark_attempt(c,record);time.sleep(cfg['pause_seconds']);detail_count+=1
                evidence_name = 'item-' + record['id'].split(':')[1]
                try:
                    text = navigate(page, record['url'], evidence_name)
                    if text is None:
                        if statuses[-1]['state'] in BLOCKED:
                            return list(records.values()), statuses
                        continue
                    if not same_vinted_item(record['url'], page.url):
                        statuses.append(dict(source='authorized_browser', state='PARSING_FAILURE', query=record['url'], error='Navigation ended on a different listing or page'))
                        continue
                    if last_missing:
                        records[record['id']] = removed_record(record, text)
                        successful_details.append(record['id'])
                        continue
                    raw = raws.get(record['id'], {'url':record['url'],'title':record['title'],'country':record['country'],'currency':record['currency'],'price':None})
                    detail = read_detail(page, raw, record, text)
                    if detail is not None:
                        records[record['id']] = detail
                except Exception as exc:
                    if not transient(exc):
                        raise
                    statuses.append(dict(source='authorized_browser', state='SEARCH_PROVIDER_FAILURE', query=record['url'], error=type(exc).__name__))
                    diagnostic = evidence/(evidence_name+'.txt')
                    if not diagnostic.exists():
                        diagnostic.write_text(type(exc).__name__)
            if statuses: statuses[-1].update(detail_plan=metrics,details_attempted=detail_count)
        except Exception as e:
            statuses.append({'source':'authorized_browser','state':'PARTIAL_CHECK' if isinstance(e,RunBudgetExceeded) else 'SEARCH_PROVIDER_FAILURE','query':active_url,'error':type(e).__name__+': '+str(e)[:160]})
            if active_search_term: statuses[-1].update(marketplace='vinted',search_term=active_search_term,duration_seconds=round(time.monotonic()-query_tick,3))
        finally:
            if statuses: statuses[-1].update(details_attempted=detail_count,detail_success_ids=successful_details,navigation_retry_events=retry_events,evidence=str(evidence))
            browser.close()
    return list(records.values()),statuses
