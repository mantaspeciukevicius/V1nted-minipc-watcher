"""Conservative seller-configuration evidence in Lithuanian, Polish and English."""
import re
from decimal import Decimal

EUR_NUMBER = r'\d+(?:[.,]\d{1,2})?'
VINTED_FEE_TOTAL = re.compile(
    rf'^\s*(?:({EUR_NUMBER})\s*€\s*įsk\.?\s*Vinted mokestį|'
    rf'€\s*({EUR_NUMBER})\s*incl\.?\s*Vinted fee)\s*$',
    re.I | re.M,
)

def evidence(text):
    t=text.lower();flags=[]
    patterns={
      'RAM_NOT_INSTALLED':r'without\s+ram|no\s+ram|be\s+(?:ram|(?:operatyviosios\s+)?atminties)|bez\s+(?:pamięci\s+)?ram|ram\s+(?:nepridedama|nėra|brak)|brak\s+(?:pamięci\s+)?ram',
      'OPTIONAL_CONFIGURATION':r'barebones?|(?:optional|papildomai|atskirai|opcjonaln\w*|za dopłatą|už papildomą).{0,35}(?:ram|gb|ssd)|(?:ram|\d+\s*gb).{0,20}(?:optional|papildomai|atskirai|za dopłatą)|(?:galima|możliwość).{0,20}(?:pridėti|dokupienia|dokupić)',
      'STORAGE_MISSING':r'without\s+(?:ssd|storage|disk)|no\s+ssd|be\s+(?:ssd|disko|diskų)|bez\s+(?:dysku|ssd)|brak\s+dysku',
      'POWER_ADAPTER_MISSING':r'without\s+(?:power\s+)?adapter|no\s+(?:power\s+)?adapter|be\s+(?:maitinimo|adapterio)|bez\s+zasilacza|brak\s+zasilacza',
      'DEFECTIVE':r'\b(?:broken|defective|neveikia|sugedęs|uszkodzony|niesprawny)\b',
    }
    for flag,pattern in patterns.items():
        if re.search(pattern,t,re.S): flags.append(flag)
    # Exclude marketplace fee totals and shipping charges from configuration pricing.
    offer_lines=[line for line in VINTED_FEE_TOTAL.sub('', t).splitlines() if not re.search(r'siuntim|pristatym|wysyłk|dostaw|shipping|delivery',line)]
    amounts = {
        Decimal((prefix or suffix).replace(',', '.'))
        for prefix, suffix in re.findall(
            rf'€\s*({EUR_NUMBER})(?!\d|[.,]\d)|(?<![\w.,])({EUR_NUMBER})\s*(?:€|eur\b)',
            '\n'.join(offer_lines),
        )
    }
    if len(amounts)>1: flags.append('MULTIPLE_CONFIGURATION_PRICES')
    return flags

def memory_text(text):
    # Strip supported capacities before installed RAM extraction.
    unit = r'(?:gb|go|гб|gib|mb)'
    number = rf'(?:[124]\s*[x×]\s*)?\d+\s*{unit}\b'
    capacity = rf'{number}(?:\s*(?:[+/]|\bor\b)\s*{number})*'
    memory = r'(?:ram|memory|(?:lp)?ddr[345]|(?:operatyvioji\s+)?atmintis|pamięć)(?:\s+(?:ram|(?:lp)?ddr[345]))?'
    limits = (
        r'supports?(?:\s+up\s+to)?|up\s+to|max(?:imum)?(?:\s+supported)?'
        r'|palaiko(?:\s+iki)?|maksimaliai|maksimali|maksymalnie|maksymalna'
        r'|obsługuje(?:\s+do)?|rozbudowa\s+do|galima\s+(?:padidinti|išplėsti)\s+iki|iki'
    )
    text = re.sub(rf'\b(?:{limits})\s*(?:{memory})?\s*[:=]?\s*{capacity}', '', text, flags=re.I)
    return re.sub(rf'\b{capacity}(?:\s+{memory})?\s+(?:maximum|max|supported)\b', '', text, flags=re.I)
