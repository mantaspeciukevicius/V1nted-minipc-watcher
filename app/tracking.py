"""Private per-installation watch settings shared by the scheduler and menu."""
from contextvars import ContextVar
import json
import re

KEY = 'telegram_tracking_v1'
DEFAULT = {'pcs': True, 'skyzone': True, 'mobula': True, 'terms': [], 'skyzone_max': None}
CURRENT = ContextVar('tracking_settings', default=DEFAULT)
CUSTOM = 'keyword_watch'
MOBULA = 'mobula_drone'
MOBULA_TERMS = ('Mobula6', 'Mobula7')
MOBULA_MODEL = re.compile(r'\bmobula[\s-]*([67])(?=\b|hd(?:zero)?\b|eco\b)', re.I)
MOBULA_PART = re.compile(
    r'\b(?:frames?|motors?|props?|propellers?|canop(?:y|ies)|chargers?|receivers?|cameras?|antennas?|'
    r'goggles?|parts?|spares?|aio|fc|esc|cases?|batter(?:y|ies)|rėm\w*|varikli\w*|propeler\w*|'
    r'dalim\w*|neveikia|suged\w*|broken|defective)\b', re.I)
MOBULA_FAULT = re.compile(r'\b(?:for parts|parts only|neveikia|suged\w*|not working|defective)\b', re.I)


def mobula_model(title):
    match = MOBULA_MODEL.search(title)
    return 'Mobula' + match[1] if match else None


def mobula_candidate(title, description=''):
    # Accessories included after the drone name do not turn it into a parts listing.
    item = re.split(r'\+|\b(?:with|su)\b', title, maxsplit=1, flags=re.I)[0]
    return bool(mobula_model(item) and not MOBULA_PART.search(item)
                and not MOBULA_FAULT.search(title + ' ' + description))


def load(c):
    row = c.execute('SELECT value FROM app_settings WHERE key=?', (KEY,)).fetchone()
    return dict(DEFAULT, **json.loads(row[0])) if row else dict(DEFAULT)

def current():
    return CURRENT.get()

def words(value):
    return ' '.join(re.findall(r'[^\W_]+', value.casefold()))

def term_match(title):
    title = ' '+words(title)+' '
    return next((term for term in current()['terms'] if ' '+words(term)+' ' in title), None)

def enabled(record):
    kind=record.get('product_type')
    if kind==MOBULA:return current().get('mobula', True)
    if kind==CUSTOM:return bool(term_match(record.get('title','')))
    return current()['skyzone'] if kind=='fpv_goggles' else current()['pcs']

def queries(base, skyzone=()):
    cfg=current()
    return list(dict.fromkeys([*(skyzone if cfg['skyzone'] else ()), *cfg['terms'], *(MOBULA_TERMS if cfg.get('mobula', True) else ()), *(base if cfg['pcs'] else ())]))

def view(cfg):
    cap=cfg['skyzone_max']
    return '\n'.join([
        'Tracking on Vinted.lt and Skelbiu.lt',
        'Mini PCs: '+('on (existing CPU and RAM rules)' if cfg['pcs'] else 'off'),
        'Skyzone: '+('on' if cfg['skyzone'] else 'off')+
        (' · menu cap €'+str(cap) if cap is not None else ' · file price policy'),
        'Mobula6 and Mobula7: '+('on' if cfg.get('mobula', True) else 'off'),
        'Extra title searches: '+(', '.join(cfg['terms']) or 'none'),
        '',
        '/add <phrase> · /remove <phrase>',
        '/settings pcs on|off · /settings skyzone on|off',
        '/settings mobula on|off',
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
