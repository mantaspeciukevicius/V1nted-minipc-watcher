"""Independent product categories sharing marketplace identity, history and outbox.

Legacy rows without product_type remain mini PCs. Skyzone prices never inherit a
CPU ceiling or the mini-PC global limit. Availability/shipping are separate facts.
"""
import json,os,re
import tracking
from pathlib import Path
from cpu_policy import assessment as cpu_assessment

PC='mini_pc';GOGGLES='fpv_goggles'
DEAL_STATES={'WITHIN_CPU_TARGET','NEGOTIATION_CANDIDATE','WATCH_MATCH','WITHIN_PRODUCT_TARGET'}
WATCH_STATES={'ABOVE_CPU_TARGET','ABOVE_HARD_LIMIT','ABOVE_PRODUCT_TARGET'}
DEFAULT={'enabled':False,'models':[],'max_asking_eur':None,'model_max_asking_eur':{},'search_term':'skyzone'}

def settings():
    p=Path(os.getenv('SKYZONE_POLICY_PATH','/config/skyzone.json'))
    return dict(DEFAULT,**json.loads(p.read_text())) if p.exists() else dict(DEFAULT)

def is_goggles(r):return r.get('product_type')==GOGGLES

def models(text):
    t=re.sub(r'\b(sky(?:[\s-]*zone)?)[\s-]*o(?=[1-9])',r'\1 0',text.lower())
    found={('SKY'+m[1]+m[2].upper()+(' PRO' if m[3] else '')) for m in re.finditer(r'\bsky(?:[\s-]*zone)?[\s-]*(0[1-9])[\s-]*([a-z])(?:[\s-]*(pro))?\b',t)}
    # Cobra alone is a common unrelated name; require Skyzone branding.
    if re.search(r'\bsky[\s-]*zone(?:\b|(?=[0o][1-9]))',t):
        found.update('COBRA'+(' '+m[1].upper() if m[1] else '') for m in re.finditer(r'\bcobra(?:[\s-]*(sd|x|s|d))?\b',t))
    return found

def branded(text):return bool(re.search(r'\bsky[\s-]*zone(?:\b|(?=[0o][1-9]))',text,re.I) or re.search(r'\bsky[\s-]*[0o][1-9][\s-]*[a-z](?:[\s-]*pro)?\b',text,re.I))

def candidate(title):
    if not branded(title):return False
    words=bool(re.search(r'\b(?:goggles?|headset|akiniai|akinius|okulary|ochelari|brille|lunettes|gafas)\b',title,re.I))
    return words or bool(models(title))

def parse(title,description='',details=False):
    """Seller claims only: complete goggles, accessories/defects, model ambiguity."""
    text=title+'\n'+description;found=models(text);flags=[]
    accessories=r'\b(?:receiver|module|steady[ -]?view|antenna|antennas|antena|anteny|battery|baterija|batteries|strap|headstrap|foam|faceplate|replacement|cable|kabelis|case|etui|dėklas|bag|sticker|poster|manual|shirt|packaging|monitor|screen|vrx|vtx|transmitter|air[ -]?unit)\b'
    bundle=bool(re.search(r'\+|\b(?:bundle|with|su|komplekt\w*)\b',title,re.I))
    missing_receiver=bool(re.search(r'without (?:a )?(?:receiver|module)|no receiver|be imtuvo|bez odbiornika',title,re.I))
    prefix=re.split(r'\+|\bwith\b|\bsu\b',title,maxsplit=1,flags=re.I)[0]
    accessory_prefix=bool(re.search(accessories,prefix,re.I)) and not re.search(r'\b(?:goggles?|akiniai|okulary|brille|lunettes)\b',prefix,re.I)
    accessory=bool(re.search(accessories,title,re.I)) and (not bundle or accessory_prefix) and not missing_receiver
    accessory=accessory or bool(re.search(r'\b(?:for|fits|compatible with|skirta|skirti|do)\s+(?:skyzone|sky[ -]?[0o][1-9])',title,re.I))
    defective=bool(re.search(r'\b(?:broken|defective|not working|for parts|spares only|neveikia|suged\w*|dalims|uszkodz\w*|niesprawn\w*)\b',text,re.I))
    if accessory:flags.append('ACCESSORY_ONLY')
    if defective:flags.append('DEFECTIVE')
    if len(found)>1:flags.append('GOGGLES_MODEL_CONFLICT')
    model=next(iter(found)) if len(found)==1 else None
    if accessory or defective:cls='REJECTED'
    elif len(found)>1 or not candidate(title):cls='NEEDS_MANUAL_REVIEW'
    else:cls='VERIFIED_MATCH' if details and model else 'LIKELY_MATCH_UNVERIFIED'
    return dict(product_type=GOGGLES,brand='Skyzone',goggles_model=model,cpu=None,ram_gb=None,classification=cls,configuration_flags=flags)

_UNSET=object()
def assess(r,amount=_UNSET,classification=None):
    amount=r.get('asking_eur') if amount is _UNSET else amount
    cls=classification or r.get('classification','NEEDS_MANUAL_REVIEW')
    if r.get('product_type')in {tracking.CUSTOM, tracking.MOBULA}:
        return dict(deal_state='WATCH_MATCH' if tracking.enabled(r) and cls in {'LIKELY_MATCH_UNVERIFIED','VERIFIED_MATCH'} else 'UNSUITABLE',
                    cpu_max_asking_eur=None,below_target_eur=None,cpu_reference={})
    if not is_goggles(r):return cpu_assessment(r.get('cpu'),amount,cls)
    cfg=settings();maximum=cfg.get('model_max_asking_eur',{}).get(r.get('goggles_model'),cfg.get('max_asking_eur'))
    if tracking.current()['skyzone_max'] is not None:maximum=tracking.current()['skyzone_max']
    if maximum is not None:
        maximum=float(maximum)
        if maximum<0:raise ValueError('Skyzone asking-price maximum must be nonnegative')
    allowed=[str(v).upper() for v in cfg.get('models',[])]
    if cls=='REJECTED':state='UNSUITABLE'
    elif not cfg.get('enabled') or not tracking.enabled(r):state='CATEGORY_DISABLED'
    elif allowed and (r.get('goggles_model') or '').upper() not in allowed:state='MODEL_FILTERED'
    elif cls=='NEEDS_MANUAL_REVIEW':state='CONFIGURATION_REVIEW'
    elif maximum is None:state='WATCH_MATCH'
    elif amount is None:state='PRICE_UNKNOWN'
    elif amount<=maximum:state='WITHIN_PRODUCT_TARGET'
    else:state='ABOVE_PRODUCT_TARGET'
    return dict(deal_state=state,product_max_asking_eur=maximum,cpu_max_asking_eur=None,below_target_eur=round(maximum-amount,2) if maximum is not None and amount is not None else None,cpu_reference={})

def search_terms(queries,config_dir=None):
    cfg=settings() if config_dir is None else dict(DEFAULT,**json.loads((config_dir/'skyzone.json').read_text())) if (config_dir/'skyzone.json').exists() else dict(DEFAULT)
    term=str(cfg.get('search_term','skyzone')).strip()
    if cfg.get('enabled') and term:
        return tracking.queries([q for q in queries if q.casefold()!=term.casefold()],[term])
    return tracking.queries(queries)
