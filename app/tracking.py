"""Private per-installation watch settings shared by the scheduler and menu."""
from contextvars import ContextVar
import json
import re
import time

KEY = 'telegram_tracking_v1'
DEFAULT = {'pcs': True, 'skyzone': True, 'mobula': True, 'terms': [], 'skyzone_max': None}
CURRENT = ContextVar('tracking_settings', default=DEFAULT)
CUSTOM = 'keyword_watch'
MOBULA = 'mobula_drone'
WHOOP_FREQUENT = ('Mobula6', 'Mobula7', 'Air65')
WHOOP_ROTATING_MODELS = ('Air75', 'Meteor65', 'Meteor75', 'Meteor85', 'Mobula8', 'Mobeetle6')
WHOOP_ROTATING = (*WHOOP_ROTATING_MODELS, 'Meteor65 Pro', 'Meteor75 Pro')
WHOOP_MODELS = {
    re.sub(r'[^a-z0-9]', '', model.lower()): model
    for model in (*WHOOP_FREQUENT, *WHOOP_ROTATING_MODELS)
}
WHOOP_MODEL = re.compile(
    r'\b((?:mobula[\s-]*[678]|air[\s-]*(?:65|75)|meteor[\s-]*(?:65|75|85)|mobeetle[\s-]*6))'
    r'(?=\b|(?:hd(?:zero)?|eco|pro|se)\b)', re.I
)


def extra_whoop_query(term):
    return term in ('Air65', *WHOOP_ROTATING)


WHOOP_CASE_OR_FRAME = (
    r'frames?|chassis|housings?|cases?|shells?|'
    r'rėm(?:as|ai|o|ų|el\w*)|rem(?:as|ai|o|u)|korpus\w*|dėkl\w*|dekl\w*|'
    r'pude[łl][a-ząćęłńóśźż]*|waliz\w*|lagamin\w*|dėžut\w*|dezut\w*|'
    r'etui|étui|futerał\w*|pokrowi\w*|ram(?:a|ka|y|ki|kę|ek)|obudow\w*|'
    r'châssis|gehaeuse|gehäuse|rahmen'
)
WHOOP_PART = (
    rf'{WHOOP_CASE_OR_FRAME}|'
    r'motors?|props?|propellers?|canop(?:y|ies)|chargers?|receivers?|cameras?|antennas?|'
    r'goggles?|parts?|spares?|aio|fc|esc|batter(?:y|ies)|'
    r'varikli\w*|propeler\w*|sraigt\w*|įkrovikl\w*|dalim\w*|'
    r'silnik\w*|[śs]mig[łl]\w*|ładowark\w*|ladowark\w*|'
    r'akumulator\w*|odbiornik\w*|kamerek|kamerk\w*|anten\w*'
)
WHOOP_ACCESSORY_ONLY = re.compile(
    rf'\b(?:(?:only|just|tik|tylko|nur|seulement)\s+(?:{WHOOP_PART})|'
    rf'(?:{WHOOP_PART})\s+only|'
    r'(?:without|no|be|bez|sans)\s+(?:the\s+)?(?:drone|dron\w*|quadcopter|whoop)|'
    r'(?:drone|quadcopter|whoop)\s+not included|'
    r'dron\w*\s+(?:neparduodamas|nepridedamas|nie\s+(?:jest\s+)?w\s+zestawie))\b',
    re.I,
)

MOBULA_PART = re.compile(rf'\b(?:{WHOOP_PART}|neveikia|suged\w*|broken|defective)\b', re.I)
WHOOP_KEYBOARD = re.compile(
    r'\b(?:nuphy|keyboards?|keycaps?|klaviat[ūu]r\w*|klawiatur\w*|tastatur\w*|claviers?)\b',
    re.I,
)
MOBULA_FAULT = re.compile(
    r'\b(?:for parts|parts only|neveikia|suged\w*|not working|defective|'
    r'uszkodz\w*|niesprawn\w*|nie działa|na części)\b',
    re.I,
)


def mobula_model(title):
    match = WHOOP_MODEL.search(title)
    return WHOOP_MODELS[re.sub(r'[^a-z0-9]', '', match[1].lower())] if match else None


def mobula_candidate(title, description=''):
    # Accessories included after the drone name do not turn it into a parts listing.
    item = re.split(r'\+|\b(?:with|su|z|avec|mit)\b', title, maxsplit=1, flags=re.I)[0]
    evidence = title + '\n' + description
    return bool(mobula_model(item) and not MOBULA_PART.search(item)
                and not WHOOP_KEYBOARD.search(title)
                and not WHOOP_ACCESSORY_ONLY.search(evidence)
                and not MOBULA_FAULT.search(evidence))


def load(c):
    row = c.execute('SELECT value FROM app_settings WHERE key=?', (KEY,)).fetchone()
    return dict(DEFAULT, **json.loads(row[0])) if row else dict(DEFAULT)

def current():
    return CURRENT.get()

def words(value):
    return ' '.join(re.findall(r'[^\W_]+', value.casefold()))

# Spacing and punctuation within a known model code are optional.
RECEIVER_MODELS = {
    'vsx s520': r'(?:v ?s ?x ?|pioneer )s ?5 ?2 ?0(?! ?d\b)',
    'vsx s520d': r'(?:v ?s ?x ?|pioneer )s ?5 ?2 ?0 ?d',
    'vsx 534': r'v ?s ?x ?5 ?3 ?4',
    'vsx 535': r'v ?s ?x ?5 ?3 ?5(?: ?d ?a ?b)?',
    'tx l50': r'(?:t ?x ?|onkyo )l ?5 ?0',
    'tx sr393': r'(?:t ?x ?|onkyo )s ?r ?3 ?9 ?3',
    'tx sr494': r'(?:t ?x ?|onkyo )s ?r ?4 ?9 ?4',
    'dsx 3': r'd ?s ?x ?3',
}

# Keys match the saved watch terms. Patterns operate on normalized title words.
WATCH_ALIASES = {
    'rapidfire': r'rapid ?fire',
    'tbs fusion': r'tbs ?fusion|team blacksheep fusion|(?:fpv|analog) fusion|fusion (?:vrx|fpv|module|modulis)',
    **RECEIVER_MODELS,
    'stokke tripp trapp': r'tripp ?trapp|stokke (?:trip ?trapp?|tripp tarpp)',
}
BATTERY_TERM = '1s lipo'
BATTERY_QUERIES = ('betafpv batteries', 'air65 parts', '1s 450mah', '1s 500mah', '1s 550mah', 'bt2.0 battery',
                   '1s baterija', '1s akumuliatorius', '1s battery', '1s 300mah', '1s 530mah', '1s 480mah', '1s 580mah', 'a30 1s')
WATCH_QUERY_VARIANTS = {
    'rapidfire': ('rapid fire',),
    'tbs fusion': ('fusion module', 'fusion vrx'),
    'vsx s520': ('vsx-s520', 'pioneer s520'),
    'vsx s520d': ('vsx-s520d', 'pioneer s520d'),
    'tx l50': ('tx-l50', 'onkyo l50', 'txl50'),
    'vsx 534': ('vsx-534', 'vsx534'),
    'vsx 535': ('vsx-535', 'vsx535', 'vsx-535dab'),
    'tx sr393': ('tx-sr393', 'txsr393'),
    'tx sr494': ('tx-sr494', 'txsr494'),
    'dsx 3': ('dsx-3', 'dsx3'),
    'stokke tripp trapp': ('tripp trapp', 'tripptrapp', 'stokke trip trap'),
}


def title_matches(term, title):
    normalized = words(term)
    pattern = WATCH_ALIASES.get(normalized, re.escape(normalized))
    if normalized == BATTERY_TERM:
        return battery_title(title)
    return bool(normalized and re.search(r'(?<!\w)(?:' + pattern + r')(?!\w)', words(title)))


BATTERY_WORDS = re.compile(
    r'\b(?:li ?po|li ?hv|batter\w*|baterij\w*|akumuliator\w*|akumulator\w*|'
    r'cnhl|tattu|gnb|lava|webleed\w*|betafpv|tiny whoop)\b')
MINISTAR_TITLE = re.compile(r'(?:cnhl )?(?:mini ?star|minister)')
BATTERY_BRAND = re.compile(r'\b(?:beta ?fpv|cnhl|tattu|gnb|webleed\w*)\b')
WHOOP_PARTS = re.compile(r'\b(?:parts|części|dalys|spares)\b')
BATTERY_FAULT = re.compile(r'\b(?:ne visos veikia|not all (?:work|working)|some (?:do not|don t) work|'
                           r'puffed|swollen|nie wszystkie działają)\b')
BATTERY_OTHER_ITEM = re.compile(
    r'\b(?:[2-9] ?s(?:[1-9] ?p)?|chargers?|įkrovikl\w*|pakrovėj\w*|'
    r'pigtails?|adapters?|dronas|drone|quadcopter)\b')
SINGLE_CELL = re.compile(r'\b1 ?s(?:1 ?p)?\b')
BATTERY_CAPACITY = re.compile(r'\b(\d+) ?mah\b')
WATCH_CAPACITIES = {'300', '450', '480', '500', '530', '550', '580'}


def battery_subject(title):
    return words(re.split(r'\+|\b(?:with|su)\b', title, maxsplit=1, flags=re.I)[0])


def battery_candidate(title):
    subject = battery_subject(title)
    if MINISTAR_TITLE.fullmatch(subject):
        return True
    if BATTERY_OTHER_ITEM.search(subject):
        return False
    if ((BATTERY_BRAND.search(subject) and BATTERY_WORDS.search(subject)
         and re.search(r'\b(?:batter\w*|baterij\w*|bateri\w*|akumulator\w*|akumuliator\w*)\b', subject))
            or (WHOOP_PARTS.search(subject)
                and re.search(r'\b(?:aira? ?65|air ?75|mobula ?[67]|meteor ?(?:65|75))\b', subject))):
        return True
    capacity = BATTERY_CAPACITY.search(subject)
    return bool(SINGLE_CELL.search(subject) and BATTERY_WORDS.search(subject)
                and not BATTERY_OTHER_ITEM.search(subject)
                and (not capacity or capacity[1] in WATCH_CAPACITIES))


def battery_title(title, description=''):
    if not battery_candidate(title) or BATTERY_FAULT.search(words(title + ' ' + description)):
        return False
    subject = battery_subject(title)
    capacity = BATTERY_CAPACITY.search(subject)
    if capacity and SINGLE_CELL.search(subject):
        return capacity[1] in WATCH_CAPACITIES
    # In a parts bundle, use one line/sentence of evidence for both specs.
    for section in re.split(r'[\n;]|(?<=[.!?])\s+', description):
        detail = words(section)
        capacities = BATTERY_CAPACITY.findall(detail)
        if (SINGLE_CELL.search(subject + ' ' + detail)
                and WATCH_CAPACITIES.intersection(capacities)
                and not re.search(r'\b[2-9] ?s(?:[1-9] ?p)?\b', detail)):
            return True
    return False


def term_match(title, description=""):
    # The D model must win when a seller writes its suffix as a separate word.
    terms = sorted(current()['terms'], key=lambda term: words(term) != 'vsx s520d')
    return next((term for term in terms if (battery_title(title, description) if words(term) == BATTERY_TERM
                     else title_matches(term, title) and watch_item(words(term), title))), None)


def watch_item(term, title):
    normalized = words(title)
    # Keep accessories included with the item from disqualifying the bundle.
    subject = words(re.split(r'\+|\b(?:with|su|z)\b', title, maxsplit=1, flags=re.I)[0])
    if term == 'rapidfire':
        return bool(re.search(r'\b(?:immersion ?rc|fpv|analog\w*|vrx|module|modul\w*)\b', normalized)
                    and not re.search(r'\b(?:corsair|shimano|parkside|screwdriver|keyboard|klaviat\w*|'
                                      r'klawiatur\w*|megztin\w*|jeans|spodnie)\b', subject))
    if term == 'stokke tripp trapp':
        return not re.search(
            r'\b(?:car ?seats?|automobilin\w*|auto kėdut\w*|autokėdut\w*|'
            r'fotelik samochodowy|autositz|isofix|gultuk\w*|newborn set|infant (?:lounger|bouncer)|tipo|style|replica)\b', subject)
    if term in RECEIVER_MODELS:
        return not re.search(r'\b(?:remote|pult\w*|pilot|manual|instrukcij\w*)\b', subject)
    return True


def enabled(record):
    kind=record.get('product_type')
    if kind == MOBULA:
        title = record.get('title')
        return current().get('mobula', True) and (
            not title or mobula_candidate(title, record.get('description') or '')
        )
    if kind==CUSTOM:return bool(term_match(record.get('title',''), record.get('description') or ''))
    return current()['skyzone'] if kind=='fpv_goggles' else current()['pcs']

def queries(base, skyzone=()):
    cfg=current()
    watch_whoops = cfg.get('mobula', True)
    terms = [*(skyzone if cfg['skyzone'] else ()), *cfg['terms'],
             *(WHOOP_FREQUENT[:2] if watch_whoops else ()), *(base if cfg['pcs'] else ())]
    if watch_whoops:
        rotation = int(time.time() // 1800) % len(WHOOP_ROTATING)
        terms.extend((WHOOP_FREQUENT[2], WHOOP_ROTATING[rotation]))
    variants = [alias for term in cfg['terms'] for alias in WATCH_QUERY_VARIANTS.get(words(term), ())]
    if BATTERY_TERM in cfg['terms']:
        battery_rotation = int(time.time() // 1800) % len(BATTERY_QUERIES)
        terms.remove(BATTERY_TERM)
        terms[0:0] = [BATTERY_TERM, BATTERY_QUERIES[battery_rotation]]
    if variants:
        rotation = int(time.time() // 1800) % len(variants)
        terms.insert(int(bool(skyzone and cfg['skyzone'])) + len(cfg['terms']), variants[rotation])
    return list(dict.fromkeys(terms))

def view(cfg):
    cap=cfg['skyzone_max']
    return '\n'.join([
        'Tracking on Vinted.lt and Skelbiu.lt',
        'Mini PCs: '+('on (existing CPU and RAM rules)' if cfg['pcs'] else 'off'),
        'Skyzone: '+('on' if cfg['skyzone'] else 'off')+
        (' · menu cap €'+str(cap) if cap is not None else ' · file price policy'),
        'FPV whoops (Air, Meteor, Mobula and Mobeetle): '+('on' if cfg.get('mobula', True) else 'off'),
        'Extra title searches: '+(', '.join(cfg['terms']) or 'none'),
        '',
        '/add <phrase> · /remove <phrase>',
        '/settings pcs on|off · /settings skyzone on|off',
        '/settings whoops on|off',
        '/settings skyzone_max <euros>|default',
    ])

def edit(c, command, argument):
    c.execute('BEGIN IMMEDIATE')
    try:
        cfg=load(c)
        if command in {'add','remove'}:
            term=words(argument)
            if not 3<=len(term)<=48 or len(term.split())>7:
                return 'Enter a specific search phrase (3–48 characters).'
            terms=list(cfg['terms'])
            if command=='add' and term not in terms:
                if len(terms)>=2:return 'Two extra searches are allowed. Remove one first.'
                terms.append(term)
            elif command=='remove':
                if term not in terms:return 'That phrase is not tracked. Use /tracking to see your list.'
                terms.remove(term)
            cfg['terms']=terms
        else:
            parts=argument.lower().split()
            if len(parts)!=2:return view(cfg)
            key,value=parts
            if key == 'whoops':
                key = 'mobula'
            if key in {'pcs','skyzone','mobula'} and value in {'on','off'}:
                cfg[key]=value=='on'
            elif key=='skyzone_max' and (value=='default' or re.fullmatch(r'[1-9][0-9]{0,4}',value)):
                cfg[key]=None if value=='default' else int(value)
            else:return 'Invalid setting.\n'+view(cfg)
        c.execute('INSERT OR REPLACE INTO app_settings VALUES(?,?)',(KEY,json.dumps(cfg)))
        c.commit()
        return 'Saved for the next check.\n\n'+view(cfg)
    finally:
        if c.in_transaction:c.rollback()
