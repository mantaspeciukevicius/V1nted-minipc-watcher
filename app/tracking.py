"""Private per-installation watch settings shared by the scheduler and menu."""
from contextvars import ContextVar
import json
import re

KEY = 'telegram_tracking_v1'
DEFAULT = {'pcs': True, 'skyzone': True, 'terms': [], 'skyzone_max': None}
CURRENT = ContextVar('tracking_settings', default=DEFAULT)
CUSTOM = 'keyword_watch'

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
    if kind==CUSTOM:return bool(term_match(record.get('title','')))
    return current()['skyzone'] if kind=='fpv_goggles' else current()['pcs']

def queries(base, skyzone=()):
    cfg=current()
    return list(dict.fromkeys([*(skyzone if cfg['skyzone'] else ()), *cfg['terms'], *(base if cfg['pcs'] else ())]))

def view(cfg):
    cap=cfg['skyzone_max']
    return '\n'.join([
        'Tracking on Vinted.lt and Skelbiu.lt',
        'Mini PCs: '+('on (existing CPU and RAM rules)' if cfg['pcs'] else 'off'),
        'Skyzone: '+('on' if cfg['skyzone'] else 'off')+
        (' · menu cap €'+str(cap) if cap is not None else ' · file price policy'),
        'Extra title searches: '+(', '.join(cfg['terms']) or 'none'),
        '',
        '/add <phrase> · /remove <phrase>',
        '/settings pcs on|off · /settings skyzone on|off',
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
            if key in {'pcs','skyzone'} and value in {'on','off'}:
                cfg[key]=value=='on'
            elif key=='skyzone_max' and (value=='default' or re.fullmatch(r'[1-9][0-9]{0,4}',value)):
                cfg[key]=None if value=='default' else int(value)
            else:return 'Invalid setting.\n'+view(cfg)
        c.execute('INSERT OR REPLACE INTO app_settings VALUES(?,?)',(KEY,json.dumps(cfg)))
        c.commit()
        return 'Saved for the next check.\n\n'+view(cfg)
    finally:
        if c.in_transaction:c.rollback()
