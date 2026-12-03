"""Conservative seller-configuration evidence in Lithuanian, Polish and English."""
import re
from decimal import Decimal

EUR_NUMBER = r'\d+(?:[.,]\d{1,2})?'
MEMORY_UNIT = r'(?:gb|go|гб|gib|mb)\b'
MEMORY_MODULE_CAPACITY = rf'(?:[124]\s*[x×]\s*)?\d+\s*{MEMORY_UNIT}'
RAM_NOT_INCLUDED = (
    rf'\bram\s*[:=]?\s*(?:{MEMORY_MODULE_CAPACITY}\s*)?'
    r'\(?\s*(?:not (?:included|installed)|sold separately)\b'
)
DEFECT_TERM = r'broken|defective|neveikia|sugedęs|uszkodzony|niesprawny'
VINTED_FEE_TOTAL = re.compile(
    rf'^\s*(?:({EUR_NUMBER})\s*€|€\s*({EUR_NUMBER}))\s*'
    r'(?:įsk\.?\s*Vinted mokestį|(?:incl|inkl)\.?\s*Vinted[ -]+(?:fee|kosten|gebühr))\s*$',
    re.I | re.M,
)
OFFER_EUR_AMOUNT = re.compile(
    rf'(?:€|\beur)[^\S\r\n]*({EUR_NUMBER})(?!\d|[.,]\d)'
    rf'|(?<![\w.,])({EUR_NUMBER})[^\S\r\n]*(?:€|eur\b)',
    re.I,
)
NON_OFFER_PRICE_LABEL = re.compile(
    r'\b(?:shipping|delivery|siuntimas|siuntimo|pristatymas|pristatymo|wysyłka|wysyłki|dostawa|dostawy'
    r'|(?:originally\s+)?paid|bought\s+for|original(?:\s+purchase)?\s+price'
    r'|pirkta\s+už|mokėjau|kainavo|kupiłem\s+za|kupiłam\s+za|kosztował[ao]?)'
    r'(?:\s*[:=]?\s+(?:costs?|price|charge|kaina|koszt|from|nuo|od))*\s*[:=]?\s*$',
    re.I,
)

def evidence(text):
    t=text.lower();flags=[]
    defect_text = re.sub(rf"\b(?:not|isn['’]t|nie|ne)[ \t]+(?:{DEFECT_TERM})\b", '', t)
    patterns={
      'RAM_NOT_INSTALLED':r'\b(?:without\s+ram|no\s+ram|be\s+(?:ram|(?:operatyviosios\s+)?atminties)|bez\s+(?:pamięci\s+)?ram|ram\s+(?:nepridedama|nėra|brak)|brak\s+(?:pamięci\s+)?ram)\b|' + RAM_NOT_INCLUDED,
      'OPTIONAL_CONFIGURATION':r'barebones?|(?:optional|papildomai|atskirai|opcjonaln\w*|za dopłatą|už papildomą).{0,35}(?:ram|gb|ssd)|(?:ram|\d+\s*gb).{0,20}(?:optional|papildomai|atskirai|za dopłatą)|(?:galima|możliwość).{0,20}(?:pridėti|dokupienia|dokupić)',
      'STORAGE_MISSING':r'without\s+(?:ssd|storage|disk)|no\s+ssd|be\s+(?:ssd|disko|diskų)|bez\s+(?:dysku|ssd)|brak\s+dysku',
      'POWER_ADAPTER_MISSING':r'without\s+(?:power\s+)?adapter|no\s+(?:power\s+)?adapter|be\s+(?:maitinimo|adapterio)|bez\s+zasilacza|brak\s+zasilacza',
    }
    for flag,pattern in patterns.items():
        if re.search(pattern,t,re.S): flags.append(flag)
    if re.search(rf'\b(?:{DEFECT_TERM})\b', defect_text): flags.append('DEFECTIVE')
    # Ignore explicitly labeled shipping and historical prices, even on mixed-price lines.
    offer_text = VINTED_FEE_TOTAL.sub('', t)
    amounts = set()
    for match in OFFER_EUR_AMOUNT.finditer(offer_text):
        if NON_OFFER_PRICE_LABEL.search(offer_text[:match.start()]):
            continue
        amounts.add(Decimal((match[1] or match[2]).replace(',', '.')))
    if len(amounts)>1: flags.append('MULTIPLE_CONFIGURATION_PRICES')
    return flags

def memory_text(text):
    # Strip supported capacities before installed RAM extraction.
    capacity = rf'{MEMORY_MODULE_CAPACITY}(?:\s*(?:[+/]|\b(?:or|arba|lub)\b)\s*{MEMORY_MODULE_CAPACITY})*'
    memory = r'(?:ram|memory|(?:lp)?ddr[345]|(?:operatyvioji\s+)?atmintis|pamięć)(?:\s+(?:ram|(?:lp)?ddr[345]))?'
    limits = (
        r'supports?(?:\s+up\s+to)?|up\s+to|max(?:imum)?(?:\s+supported)?'
        r'|(?:expandable|upgrad(?:e)?able|upgrad(?:e|ed)|expand(?:ed)?)\s+to'
        r'|requires?(?:\s+at\s+least)?'
        r'|palaiko(?:\s+iki)?|maksimaliai|maksimali|maksymalnie|maksymalna'
        r'|obsługuje(?:\s+do)?|rozbudowa\s+do|galima\s+(?:padidinti|išplėsti)\s+iki|iki'
    )
    text = re.sub(rf'\b(?:{limits})\s*(?:{memory})?\s*[:=]?\s*{capacity}', '', text, flags=re.I)
    suffix = r'max(?:imum)?|supported|expandable|upgrad(?:e)?able|available\s+as\s+(?:an\s+)?upgrade'
    return re.sub(
        rf'\b{capacity}(?:\s+{memory})?(?:\s+|\s*\(\s*)(?:{suffix})\b',
        '',
        text,
        flags=re.I,
    )
