"""Plan product searches locally. Only public product terms and a market leave the app."""
from dataclasses import dataclass, asdict
from functools import lru_cache
import json
from pathlib import Path
import re
import online_research as web

_BUY = re.compile(r"\b(?:best (?:deal|price|value|offer)s?|deals?|bargains?|cheapest|cheaper|lowest (?:price|cost)|good price|where (?:can|should) i buy|shop for|find (?:me )?(?:a |an |the )?(?:cheap|affordable)|(?:compare|check|find|search for|look up) (?:current |the )?(?:prices|offers|listings)|for sale|te koop|goedkoopste|aanbiedingen|günstigsten?|kaufen|meilleur prix)\b",re.I)
_RAM = re.compile(r'\b(?:ram|ddr[345]|[us]?dimms?|so[ ‐‑-]?dimms?|memory (?:kits?|sticks?|upgrade|modules?))\b',re.I)
_STOP = re.compile(r"\b(?:offline|only locally|local only|never (?:send|upload|browse|search)|no (?:web|internet|network|external|online|search)|(?:without|don['’]t|do not|avoid|disable|must not|niet|geen)(?: [\w’']+){0,4} (?:browse|browsing|online|web|internet|search|network|look up|send|access|share|external|upload)|zonder internet|sin internet|sans internet|ohne internet|без интернета|بدون إنترنت)\b",re.I)
_WRITE = re.compile(r"^(?:(?:can|could|would) you |please )*(?:translate|summari[sz]e|draft|write|rephrase|rewrite|proofread|imagine|classify|explain (?:the word|what)|return only|respond only)\b",re.I)
_ALIASES={'EU':('European Union','EU countries','EU country','European market','European countries','across Europe','Europe','Europa','European Union countries','EU','E.U.','Europese Unie'),
 'NL':('Netherlands','Holland','Nederland','Dutch market'), 'DE':('Germany','Deutschland','German market'),
 'BE':('Belgium','België'), 'FR':('France','Frankrijk'), 'ES':('Spain','España'), 'IT':('Italy','Italia'),
 'GB':('United Kingdom','UK','Britain','England'), 'US':('United States','USA','U.S.','US market','the US'),
 'CA':('Canada',),'AU':('Australia',),'AT':('Austria','Österreich'),'PL':('Poland','Polska'),
 'WORLD':('worldwide','anywhere in the world','any country','global market')}
EU=frozenset('AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK'.split())


@lru_cache(maxsize=1)
def _countries():
    names={k:v[0] for k,v in _ALIASES.items()}
    try:
        table=json.loads(Path('/usr/share/iso-codes/json/iso_3166-1.json').read_text())
        for row in table['3166-1']:
            names.setdefault(row['alpha_2'],row.get('common_name',row['name']))
    except (OSError,ValueError,TypeError,KeyError):
        pass
    return names


def market(text):
    for code,aliases in _ALIASES.items():
        if any(re.search(r'(?<!\w)'+re.escape(word)+r'(?!\w)',text,re.I) for word in aliases):
            return code
    for code,name in _countries().items():
        if re.search(r'(?<!\w)'+re.escape(name)+r'(?!\w)',text,re.I):return code
    # Two-letter model tokens (MX, SE, XL, etc.) are not country codes
    # unless given alone or after an explicit market/location cue.
    match=re.search(r'(?:^|(?i:\b(?:in|to|within|from|market|country|region)\s+))([A-Z]{2})(?=\s*(?:$|[.,?!]|(?i:only|please|shops|stores|retailers|market)\b))',text.strip())
    if match and match[1] in _countries() and match[1] not in {'IT','AT','IN','IS','BE','AS','GB','DO','ME','MY','SO','NO','BY','PC','AM','CD','TV'}:
        return match[1]
    if re.fullmatch(r'[A-Z]{2}[.!]?',text.strip()) and text.strip()[:2] in _countries():
        return text.strip()[:2]
    return ''


def capacity(text):
    for pattern in (r'\b(?:to|target|want|need|total|naar|auf)\s+(\d{1,4})\s*gi?b\b',
                    r'(?<![x×\d])\b(\d{1,4})\s*gi?b\b'):
        values=re.findall(pattern,text,re.I)
        if values:return int(values[-1])
    return 0


@dataclass
class Shopping:
    item: str
    region: str=''
    ram: bool=False
    target: int=0
    generation: str=''
    inspect: bool=False
    condition: str='either'
    sticks: int=0
    form: str=''
    strict_type: bool=False

    @property
    def where(self):
        return _countries().get(self.region,'')

    def state(self):
        return asdict(self)

    def update(self,question):
        self.region=market(question) or self.region
        if re.search(r'\b(?:only new|new only|brand new|new kits? only|no (?:used|second.hand)|no marketplace)\b',question,re.I):self.condition='new'
        if re.search(r'\b(?:used only|only used|second.hand only)\b',question,re.I):self.condition='used'
        if self.ram:
            pair=re.search(r'\b([1248])\s*[x×]\s*(\d{1,3})\s*gi?b',question,re.I)
            if pair:self.sticks=int(pair[1]);self.target=int(pair[1])*int(pair[2])
            else:self.target=capacity(question) or self.target
            gen=re.search(r'\bddr[345]\b',question,re.I)
            if gen:self.generation=gen[0].upper();self.strict_type=True
            if re.search(r'\b(?:so[ ‐‑-]?dimms?|laptops?|notebooks?)\b',question,re.I):self.form='SODIMM'
            elif re.search(r'\b(?:desktops?|u?dimms?)\b',question,re.I):self.form='DIMM'
        return self

    def apply_hardware(self,inventory):
        if not self.ram:return
        devices=[m for m in inventory.get('modules',[]) if m.get('size_bytes')]
        if not devices:return
        for key,allowed,field in [('memory_type',{'DDR3','DDR4','DDR5'},'generation'),('form_factor',{'DIMM','SODIMM'},'form')]:
            values={str(m.get(key,'')).upper().replace(' ','').replace('-','') for m in devices}
            if not getattr(self,field) and len(values)==1 and values<=allowed:setattr(self,field,values.pop())
        if not self.sticks and inventory.get('slot_count')==2 and self.target and not self.target%2:self.sticks=2

    def clarification(self):
        missing=[]
        if not self.region:missing.append('where should I search for offers (a country or region, such as the EU)')
        if self.ram and not self.target:missing.append('how much total RAM do you want')
        if self.ram and not self.generation:missing.append('which DDR generation do you need')
        if self.ram and not self.form:missing.append('is this for desktop DIMMs or laptop SO-DIMMs')
        if not missing:return ''
        text=', and '.join(missing)
        return text[:1].upper()+text[1:]+'?'

    def keywords(self):
        if not self.ram:return self.item
        return f'{self.target}GB {self.generation}'+(' SODIMM' if self.form=='SODIMM' else '')


def _product(text,job):
    if web.sensitive(text):return ''
    instruction=('Extract the requested product and model as 1–8 literal words copied from the question. '
                 'Omit location, price, instructions, personal data and irrelevant words. Output just the product or NONE.')
    try:value=web._local(instruction,text,job,44).strip(' ."')
    except InterruptedError:raise
    except Exception:return ''
    if (not re.fullmatch(r"[\w +.'-]{2,75}",value) or web.sensitive(value) or value.upper()=='NONE'
            or len(value.split())>8 or not set(web._terms(value)) or
            not set(web._terms(value))<=set(web._terms(text))):return ''
    return value


def plan(text,history,inspect,job):
    """Use only the parent turn's structured plan for a short clarifying reply."""
    q=' '.join(text.split())
    if not q or len(q)>1500 or _STOP.search(q) or _WRITE.search(q):return None
    reply=not re.search(r'(?i)\b(?:capital|weather|president|population|history|currency|explain|why|translate|time in|flight|airport|write|tax rate)\b',q)
    if history and reply and len(q)<=230 and not _BUY.search(q) and (market(q) or
            (history.get('pending') and (capacity(q) or _RAM.search(q) or re.search(r'\b(?:desktop|laptop)\b',q,re.I)))):
        try:
            last=Shopping(**history['shopping'])
        except (TypeError,KeyError):return None
        if (history.get('pending') or len(q.split())<=4 or re.search(r'(?i)\b(?:search|listings|prices|offers|sellers|shops|stores|look in|what about|how about|shipping)\b',q)):
            return last.update(q)
    if not _BUY.search(q):return None
    if _RAM.search(q) and not re.search(r'\b(?:phone|smartphone|macbook|tablet|gaming pc with|laptop with)\b',q,re.I):
        return Shopping('RAM',ram=True,inspect=inspect).update(q)
    # For mixed tasks pass only an independent, public purchase clause to the planner.
    if inspect:
        parts=re.split(r'(?i)\b(?:and (?:then )?|then |also )(?=find|search|look|compare|check)|[.?!;]\s+',q)
        q=next((x for x in reversed(parts) if _BUY.search(x)),q)
    item=_product(q,job)
    if item:return Shopping(item,inspect=inspect).update(text)
