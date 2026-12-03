"""Configurable CPU purchase policy; nominal power is never wall power."""
import json, os, re
from pathlib import Path
DEFAULTS = {'N95': {'nominal_power_w': 15, 'reference_performance_pct': 99, 'max_asking_eur': 100, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, 'N100': {'nominal_power_w': 6, 'reference_performance_pct': 100, 'max_asking_eur': 120, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, 'N150': {'nominal_power_w': 6, 'reference_performance_pct': 100, 'max_asking_eur': 130, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, 'N97': {'nominal_power_w': 12, 'reference_performance_pct': 106, 'max_asking_eur': 130, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, '4300U': {'nominal_power_w': 15, 'reference_performance_pct': 138, 'max_asking_eur': 130, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, '5300U': {'nominal_power_w': 15, 'reference_performance_pct': 173, 'max_asking_eur': 140, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, '7330U': {'nominal_power_w': 15, 'reference_performance_pct': 188, 'max_asking_eur': 150, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, '5500U': {'nominal_power_w': 15, 'reference_performance_pct': 237, 'max_asking_eur': 150, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, '5600U': {'nominal_power_w': 15, 'reference_performance_pct': 290, 'max_asking_eur': 150, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, '7430U': {'nominal_power_w': 15, 'reference_performance_pct': 283, 'max_asking_eur': 150, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, '5700U': {'nominal_power_w': 15, 'reference_performance_pct': 289, 'max_asking_eur': 150, 'status': 'approved', 'reference_source': 'User-supplied estimate; not independently measured', 'idle_power_w': None}, 'N200': {'status': 'research_required', 'max_asking_eur': None, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 6, 'power_kind': 'processor_base_power', 'power_source': 'https://download.intel.com/newsroom/2023/client-computing/Intel-N-series-Processors-Media_Presentation.pdf', 'review_outcome': 'Manual review: submitted CPU Mark results do not establish improvement over N100', 'reviewed_on': '2026-11-20'}, 'N250': {'status': 'research_required', 'max_asking_eur': None, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 6, 'power_kind': 'processor_base_power', 'power_source': 'https://cdrdv2-public.intel.com/763908/n-series-processors-product-brief.pdf', 'review_outcome': 'Manual review: submitted CPU Mark results do not establish improvement over N100', 'reviewed_on': '2026-11-20'}, 'N300': {'status': 'approved', 'max_asking_eur': 130, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 7, 'power_kind': 'processor_base_power', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://download.intel.com/newsroom/2023/client-computing/Intel-N-series-Processors-Media_Presentation.pdf', 'benchmark_source': 'https://www.cpubenchmark.net/cpu.php?cpu=Intel+Core+i3-N300', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, 'N305': {'status': 'approved', 'max_asking_eur': 140, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'processor_base_power', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://download.intel.com/newsroom/2023/client-computing/Intel-N-series-Processors-Media_Presentation.pdf', 'benchmark_source': 'https://www.cpubenchmark.net/cpu.php?cpu=Intel+Core+i3-N305&id=5213', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, 'N350': {'status': 'approved', 'max_asking_eur': 130, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 7, 'power_kind': 'processor_base_power', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://cdrdv2-public.intel.com/763908/n-series-processors-product-brief.pdf', 'benchmark_source': 'https://www.cpubenchmark.net/cpu-list/all', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, 'N355': {'status': 'approved', 'max_asking_eur': 150, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'processor_base_power', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://cdrdv2-public.intel.com/763908/n-series-processors-product-brief.pdf', 'benchmark_source': 'https://www.cpubenchmark.net/cpu-list/all', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, '5425U': {'status': 'approved', 'max_asking_eur': 140, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'default_TDP', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://www.amd.com/es/support/downloads/drivers.html/processors/ryzen/ryzen-5000-series/amd-ryzen-3-5425u.html', 'benchmark_source': 'https://www.cpubenchmark.net/compare/4715vs4288/AMD-Ryzen-3-5425U-vs-AMD-Ryzen-3-5300U', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, '4500U': {'status': 'approved', 'max_asking_eur': 140, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'default_TDP', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://www.amd.com/en/support/downloads/drivers.html/processors/ryzen/ryzen-4000-series/amd-ryzen-5-4500u.html', 'benchmark_source': 'https://www.techspot.com/review/2045-amd-ryzen-4500u/', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, '4600U': {'status': 'approved', 'max_asking_eur': 150, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'default_TDP', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://valuehub.hp.com/static/amd/docs/AMD-10451%20AMD%20Ryzen%20for%20Business%20QRG%20Hawk%20PRO%20Reference%20Guide.pdf', 'benchmark_source': 'https://www.cpubenchmark.net/compare/AMD-Ryzen-5-4600U-vs-AMD-Ryzen-5-4500U/3725vs3702', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, '5625U': {'status': 'approved', 'max_asking_eur': 150, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'default_TDP', 'power_source': 'https://www.amd.com/en/support/downloads/drivers.html/processors/ryzen/ryzen-5000-series/amd-ryzen-5-5625u.html', 'benchmark_source': 'https://www.notebookcheck.net/AMD-Ryzen-5-7530U-Processor-Benchmarks-and-Specs.681702.0.html', 'price_rationale': 'Same ceiling as user-approved 5600U; similar reported multi-benchmark performance; no idle-power inference', 'reference_source': 'Research documented in CPU_RESEARCH.md; no N100-relative percentage assigned'}, '7520U': {'status': 'approved', 'max_asking_eur': 130, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'default_TDP', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://www.amd.com/en/products/processors/laptop/ryzen/7000-series/amd-ryzen-5-7520u.html', 'benchmark_source': 'https://www.cpubenchmark.net/cpu.php?cpu=Intel+Core+i3-N305&id=5213', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, '7530U': {'status': 'approved', 'max_asking_eur': 150, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'default_TDP', 'power_source': 'https://www.amd.com/en/products/processors/laptop/ryzen/7000-series/amd-ryzen-5-7530u.html', 'benchmark_source': 'https://www.notebookcheck.net/AMD-Ryzen-5-7530U-Processor-Benchmarks-and-Specs.681702.0.html', 'price_rationale': 'Same ceiling as user-approved 5600U; similar reported multi-benchmark performance; no idle-power inference', 'reference_source': 'Research documented in CPU_RESEARCH.md; no N100-relative percentage assigned'}, '5800U': {'status': 'approved', 'max_asking_eur': 150, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'default_TDP', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://www.amd.com/content/dam/amd/en/documents/partner-hub/ryzen/amd-consumer-pocket-guide-ryzen-radeon-july-2024.pdf', 'benchmark_source': 'https://www.cpubenchmark.net/compare/4102vs4788vs5215vs4750vs6016/AMD-Ryzen-7-5800U-vs-AMD-Ryzen-7-5825U-vs-AMD-Ryzen-7-7730U-vs-Intel-i5-12500H-vs-AMD-Ryzen-7-8840HS', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}, '5825U': {'status': 'approved', 'max_asking_eur': 150, 'reference_performance_pct': None, 'idle_power_w': None, 'nominal_power_w': 15, 'power_kind': 'default_TDP', 'reference_source': 'CPU_RESEARCH.md supplemental review; no N100-relative percentage assigned', 'power_source': 'https://www.amd.com/content/dam/amd/en/documents/partner-hub/ryzen/amd-consumer-pocket-guide-ryzen-radeon-july-2024.pdf', 'benchmark_source': 'https://www.cpubenchmark.net/compare/4102vs4788vs5215vs4750vs6016/AMD-Ryzen-7-5800U-vs-AMD-Ryzen-7-5825U-vs-AMD-Ryzen-7-7730U-vs-Intel-i5-12500H-vs-AMD-Ryzen-7-8840HS', 'price_rationale': 'Conservative ceiling relative to owner table; see CPU_RESEARCH.md', 'reviewed_on': '2026-11-20', 'benchmark_confidence': 'Measured/submitted system results vary by cooling and configured power; not wall-power evidence'}}
def policies():
    path=Path(os.getenv('CPU_POLICY_PATH','/config/cpu-policy.json'))
    return json.loads(path.read_text()) if path.exists() else DEFAULTS

def minimum_ram():
    return int(os.getenv('MIN_RAM_GB','12'))

def cpu_models(text):
    t=re.sub(r'\b([2-9]\d{3})[ -]+u\b',r'\1u',text.lower())
    found = {'N' + model for model in re.findall(
        r'\bn\s*-?\s*(95|97|100|150|200|250|300|305|350|355|[345]\d{3})\b', t
    )}
    found.update(model.upper() for model in re.findall(r'\b([2-9]\d{3}u)\b', t))
    found.update(
        f'{series.upper()}-{model.upper()}'
        for series, model in re.findall(r'\b(i[3579])[- ]*(\d{3,5}[a-z]{0,3})\b', t)
    )
    found.update(
        (model + suffix).upper()
        for model, suffix in re.findall(
            r'\bryzen\s+(?:[3579]\s+)?(?:pro\s+)?([2-9]\d{3})(?:[ -]*(hx3d|x3d|hs|hx|ge|xt|af|[ufhgxe]))?\b', t
        )
    )
    return found

def installed_ram(text):
    unit = r'(?:gb|go|гб|gib)\b'
    ram_size = r'(?:2|4|6|8|12|16|20|24|32|36|40|48|64|96|128|192|256)'
    compact_options = rf'\b{ram_size}\s*(?:[/–—-]|\b(?:or|lub|arba)\b)\s*{ram_size}\s*{unit}'

    non_ram = (
        r'(?:ssd|nvme|hdd|emmc|storage|disk(?:as)?|dysk|(?:usb\s+)?flash|rom|vram'
        r'|gddr[34567]x?|(?:shared\s+)?(?:video|graphics)\s+memory)\b'
    )
    interface = r'(?:m\.?2|sata|pcie(?:\s+\d(?:\.\d)?)?)\b'
    preceding = re.compile(rf'\b(?:{non_ram}(?:\s+{interface})?|{interface})\s*[:=]?\s*$')
    following = re.compile(rf'[ \t]*(?:{interface}[ \t]*)?{non_ram}')
    values = []

    def labeled_non_ram(match):
        return preceding.search(match.string[:match.start()]) or following.match(match.string, match.end())

    if any(not labeled_non_ram(match) for match in re.finditer(compact_options, text)):
        return None
    text = re.sub(compact_options, ' ', text)

    def collect_modules(match, amount):
        if not labeled_non_ram(match):
            values.append(amount)
        return ' '

    def collect_mixed_modules(match):
        if labeled_non_ram(match):
            return match[0]
        values.append(int(match[1]) + int(match[2]))
        return ' '

    modules = rf'\b([124])\s*x\s*(\d+)\s*{unit}'
    text = re.sub(modules, lambda m: collect_modules(m, int(m[1]) * int(m[2])), text)
    mixed = rf'\b(4|8|12|16|24|32)\s*{unit}\s*\+\s*(4|8|12|16|24|32)\s*{unit}'
    text = re.sub(mixed, collect_mixed_modules, text)
    mb = r'\b(4096|6144|8192|12288|16384|20480|24576|32768|40960|49152|65536|98304|131072|262144)\s*mb\s*(?:ram|ddr[345])'
    values.extend(int(match[1]) // 1024 for match in re.finditer(mb, text) if not labeled_non_ram(match))
    single = rf'\b({ram_size})\s*{unit}'
    for match in re.finditer(single, text):
        if not labeled_non_ram(match):
            values.append(int(match[1]))
    return values[0] if values and len(set(values)) == 1 else None

def parse(text):
    from configuration import memory_text, evidence
    flags = evidence(text)
    t = text.lower().replace('×', 'x')
    found = cpu_models(t)
    cpu = next(iter(found)) if len(found) == 1 else None
    incomplete = bool(set(flags) & {'RAM_NOT_INSTALLED', 'OPTIONAL_CONFIGURATION'})
    ram = None if incomplete else installed_ram(memory_text(t))
    policy=policies().get(cpu,{})
    cls='REJECTED' if ram is not None and ram<minimum_ram() else 'LIKELY_MATCH_UNVERIFIED' if cpu and ram and policy.get('status')=='approved' else 'NEEDS_MANUAL_REVIEW'
    if re.search(r'\b(charger|compatible with|power supply|chargeur|ladegerät)\b',t) and not re.search(r'\b(mini\s*(pc|computer)|komputer|ordinateur|rechner)\b',t): cpu=None; cls='NEEDS_MANUAL_REVIEW'
    if set(flags)&{'STORAGE_MISSING','POWER_ADAPTER_MISSING','MULTIPLE_CONFIGURATION_PRICES'} and cls!='REJECTED': cls='NEEDS_MANUAL_REVIEW'
    if 'DEFECTIVE' in flags: cls='REJECTED'
    return cpu,ram,cls

def assessment(cpu,amount,classification):
    p=policies().get(cpu,{})
    ceiling=p.get('max_asking_eur')
    if classification=='REJECTED': state='UNSUITABLE'
    elif p.get('status')!='approved': state='CPU_RESEARCH_REQUIRED'
    elif classification=='NEEDS_MANUAL_REVIEW': state='CONFIGURATION_REVIEW'
    elif amount is None: state='PRICE_UNKNOWN'
    elif amount>float(os.getenv('MAX_ASKING_PRICE_EUR','175')): state='ABOVE_HARD_LIMIT'
    elif ceiling is not None and amount<=ceiling*(1+float(os.getenv('NEGOTIATION_MARGIN_PERCENT','0'))/100) and amount>ceiling: state='NEGOTIATION_CANDIDATE'
    elif amount>ceiling: state='ABOVE_CPU_TARGET'
    else: state='WITHIN_CPU_TARGET'
    return dict(deal_state=state,cpu_max_asking_eur=ceiling,below_target_eur=round(ceiling-amount,2) if ceiling is not None and amount is not None else None,cpu_reference=p)
