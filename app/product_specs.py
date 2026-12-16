"""Look up a public motherboard model in a manufacturer's published specifications."""
import re

from bs4 import BeautifulSoup
from evidence import _clean
from listing_evidence import fetch_html


# Do not transmit arbitrary text attached to an otherwise plausible chipset name.
_MSI_LABELS = frozenset("""
    MAG MEG MPG PRO ACE GODLIKE UNIFY CARBON EDGE TOMAHAWK MORTAR BAZOOKA GAMING
    PLUS MAX WIFI WIFI6 WIFI6E WIFI7 AC AX DDR3 DDR4 DDR5 D3 D4 D5 II III IV V2 V3
    FORCE TORPEDO TITANIUM ARSENAL KRAIT VECTOR ECO ARTIC ARCTIC CREATION PROJECT
    ZERO PZ EDITION BLACK WHITE STEALTH SLI CROSSHAIR CROSS FIRE CROSSFIRE LITE
    POWER SHADOW HAWK BOMBER GRENADE RAIDER HERO AIR SE DELUXE MATIC PLATINUM
    A B C D E F G H I K M P S V X M2 M3 M5 M7 M9 USB3 GEN3 GEN4 GEN5
""".split())


def _msi_slug(inventory):
    # Only the public board name contributes to the URL. No machine, BIOS or DIMM IDs.
    if not isinstance(inventory, dict):
        return ''
    vendor = inventory.get('board_vendor')
    name = inventory.get('board')
    if not isinstance(vendor, str) or not isinstance(name, str) or len(name) > 85 or len(vendor) > 85:
        return ''
    if not vendor.isascii() or not name.isascii():
        return ''
    if re.sub(r'[ .,-]', '', vendor.casefold()) not in (
            'msi', 'microstarinternational', 'microstarinternationalcoltd'):
        return ''
    model = re.sub(r' *\(MS-[A-Z0-9]{4,6}\)$', '', name.strip().upper()).removeprefix('MSI ')
    if not re.fullmatch(r'[A-Z0-9]{1,14}(?:[ -][A-Z0-9]{1,14}){0,9}', model):
        return ''
    slug = model.replace(' ', '-')
    words = slug.split('-')
    # Restrict to a chipset-led name, optionally prefixed by a public motherboard series.
    start = int(words[0] in ('PRO', 'MAG', 'MEG', 'MPG'))
    if len(words) <= start or not re.fullmatch(r'[A-Z]{1,3}\d{2,4}[A-Z]{0,2}', words[start]):
        return ''
    if len(slug) > 65 or any(word not in _MSI_LABELS for word in words[start + 1:]):
        return ''
    return slug


def _single(pattern, text):
    values = {int(n) for n in re.findall(pattern, text, re.I)}
    return values.pop() if len(values) == 1 else None


def _read_memory(text):
    """Report only explicit, unambiguous values from the dedicated memory row."""
    generation = _single(r'\bDDR\s*([3456])\b', text)
    slots = _single(r'\b(\d{1,2})\s*(?:[x×]\s*(?=DDR\s*[3456]\b)|(?:[x×]\s*)?DIMM\s+slots?\b)', text)
    maximum = _single(r'\bmax(?:imum|\.)?\s+(?:total\s+)?memory\s+capacity\s*:?\s*(\d{1,4})\s*GB\b'
                      r'(?!\s*(?:per\b|/))', text)
    if not generation:
        return None
    facts = {'generation': generation}
    if slots and slots <= 32:
        facts['slots'] = slots
    if maximum:
        facts['max_gb'] = maximum
    details = [f"MSI lists {slots} DDR{generation} memory slots." if 'slots' in facts
               else f"MSI lists DDR{generation} memory."]
    if maximum:
        details.append(f'The specified maximum total memory is {maximum} GB.')
    features = []
    for pattern, label in ((r'\bdual[ -]channel\b', 'dual-channel operation'),
                           (r'\bnon[ -]?ECC\b', 'non-ECC memory'),
                           (r'\bun[ -]?buffered\b', 'unbuffered modules'),
                           (r'\bAMD\s+EXPO\b', 'AMD EXPO'), (r'\bXMP\b', 'XMP')):
        if re.search(pattern, text, re.I) and not re.search(
                r"\b(?:no|not|doesn't|unsupported|without)\b[^.;]{0,32}" + pattern, text, re.I):
            features.append(label)
    if features:
        details.append('Listed features include ' + ', '.join(features) + '.')
    for flag, description in (('JEDEC', 'JEDEC'), ('OC', 'overclocked')):
        values = re.findall(r'(?<!\d)(\d{3,5}\+?)\s*\(' + flag + r'\)', text, re.I)
        if values:
            speeds = ', '.join(dict.fromkeys(values[:24]))
            details.append(f'The DDR{generation} table marks {speeds} as {description}.')
    limits = re.findall(r'\b([12])DPC\s+([12])R\s+Max\s+speed\s+up\s+to\s+(\d{3,5}\+?)\s*(MHz|MT/s)\b', text, re.I)
    for count, rank, speed, unit in limits[:4]:
        kind = 'single' if rank == '1' else 'dual'
        noun = 'DIMM' if count == '1' else 'DIMMs'
        details.append(f'With {count} {kind}-rank {noun} per channel, MSI lists up to {speed} {unit} for overclocking.')
    facts['text'] = ' '.join(details)
    return facts


def board_reference(inventory, timeout=6):
    """Return one verified board memory specification or None for unknown models or pages."""
    slug = _msi_slug(inventory)
    if not slug or type(timeout) not in (float, int) or not 0 < timeout <= 30:
        return None
    url = f'https://www.msi.com/Motherboard/{slug}/Specification'
    try:
        response = fetch_html(url, timeout=timeout)
    except (OSError, ValueError):
        return None
    if not response:
        return None
    final, document = response
    if not isinstance(final, str) or final.rstrip('/') != url or not isinstance(document, str):
        return None
    if len(document) > 3_000_000 or document.count('<') > 60_000:
        return None
    soup = BeautifulSoup(document, 'html.parser')
    canonical = soup.select_one('link[rel="canonical"][href]')
    if canonical and canonical['href'].rstrip('/') != url:
        return None
    heading = soup.find('h1') or soup.title
    model = _clean(heading.get_text(' ', strip=True), 120) if heading else ''
    if model.upper().removeprefix('MSI ').replace(' ', '-') != slug:
        return None
    rows = []
    for row in soup.select('.content__row'):
        label = row.select_one('.cellTitle, .cellContent__title')
        if not label or label.get_text(' ', strip=True).casefold() != 'memory':
            continue
        cell = row.select_one('.cellContent') or row
        for tag in cell.select('script, style, template, [hidden]'):
            tag.decompose()
        row_text = _clean(cell.get_text(' ', strip=True), 4500)
        if row_text not in rows:
            rows.append(row_text)
    if len(rows) != 1:
        return None
    facts = _read_memory(rows[0])
    if not facts:
        return None
    return dict(url=url, title=f'MSI · {model} memory specifications', kind='page', **facts)
