"""Public catalog discovery. A card is a lead only, never evidence of a current offer."""
from concurrent.futures import ThreadPoolExecutor, wait
import re
from urllib.parse import quote_plus, urljoin, urlsplit
from bs4 import BeautifulSoup
import evidence
import listing_evidence as listing
import web_search
from shop_intent import EU

# Retailers and public marketplaces expose different search paths and card formats.
# The same adapters serve any product search. Country filters are applied again on redirects.
_SITES={
 'alternative':('NL','www.alternate.nl','/listing.xhtml?q={}'),
 'alternate':('DE','www.alternate.de','/listing.xhtml?q={}'),
 'klein':('DE','www.kleinanzeigen.de','/s-{}/k0'),
 'markt':('NL','www.marktplaats.nl','/q/{}/'),
 'idealo':('DE','www.idealo.de','/preisvergleich/MainSearchProductCategory.html?q={}'),
}
_MARKETS={'klein','markt'}
_STORES={'DE':'de','NL':'nl','IT':'it','FR':'fr','ES':'es','PL':'pl','BE':'com.be','GB':'co.uk','US':'com','CA':'ca','AU':'com.au','SE':'se','IE':'ie','IN':'in','JP':'co.jp'}
_SKIP=re.compile(r'\b(?:wanted|zoek|gezocht|inkoop|wir kaufen|ankauf|kaufe|gesuch\w*|suche|defekt|defective|broken|sold|verkocht|verkauft|reserviert|reserved|gereserveerd|ruilen|tausche|tausch|trade only|per stuk|pro stück|per stick|each stick)\b',re.I)
_NON_RAM=re.compile(r'\b(?:gaming[ -]?(?:pc|desktop)|workstation|rtx\s?\d+|laptop mit|notebook mit|macbook|imac|smartphone|bundle|mainboard|motherboard|komplett[ -]?pc|ryzen|barebone|xbox|refurbished pc|cpu[ +]|ssd|nvme|gpu|thinkpad|legion|optiplex|mini[ -]?pc)\b',re.I)
_BAD_DIMM=re.compile(r'(?<!non[ -])(?<!unbuffered[ -])\b(?:l?rdimm|registered|ecc|cudimm|server ram|servergeheugen)\b',re.I)
_SO=re.compile(r'\b(?:so[ ‐‑-]?dimms?|laptops?|notebooks?|(?:204|260|262)[ -]?pin)\b',re.I)
_DESKTOP=re.compile(r'\b(?:desktops?|u[ -]?dimms?|(?:240|288)[ -]?pin)\b',re.I)
_RAM_ACCESSORY=re.compile(r'\b(?:dummy|heat[ -]?(?:sinks?|spreaders?)|coolers?|adapters?|empty box|verpakking|leerverpackung)\b',re.I)
_ACCESSORY=re.compile(r'\b(?:cases?|covers?|protectors?|sleeves?|skins?|pouches|pouch|bags?|chargers?|charging cable|cables?|adapters?|remote control|replacement|spare parts?|batter(?:y|ies)(?![ -](?:life|powered))|accessor(?:y|ies)|hoes|tasche|hülle|ladegerät|lader|akku|netzteil|hoesjes?)\b',re.I)
_INCLUDED=re.compile(r'(?:\b(?:with|incl|includes|including|met|inclusief|mit|inkl|zonder|without|ohne)\b|[+&])\.?(?:\s+[\w-]+){0,3}\s*$',re.I)
_GENERATION=re.compile(r'\bddr[ -]?([345])(?=$|[^\d])',re.I)
_VARIANT={'pro','max','ultra','ti','xt','super','plus','mini','lite'}


def _accessory_only(title,pattern):
    component=pattern.search(title)
    return bool(component and not _INCLUDED.search(title[:component.start()]))


def short(text,n=220):
    return ' '.join((text or '').split())[:n]


def clean_title(s):
    return short(re.sub(r'[^\w ()+/.,×–:®-]',' ',s or ''),130)


def matches(spec,title,context='',strict=False):
    """Match identity before comparing prices. For RAM check form, generation and kit size."""
    if not title or _SKIP.search(title):return False
    if not spec.ram:
        words=set(web_search._words(spec.item))
        if not _ACCESSORY.search(spec.item) and _accessory_only(title,_ACCESSORY):return False
        # A snippet can help us find candidates, but may mention several other models.
        found=set(web_search._words(title if strict else title+' '+context[:180]))
        required={w for w in words if any(c.isdigit() for c in w) or w in _VARIANT or _ACCESSORY.fullmatch(w)}
        return bool(words) and required<=found and len(words & found)>=min(len(words),max(2,round(len(words)*.7)))
    text=(title+' '+context[:450]).lower().replace('×','x').replace('✕','x')
    text=re.sub(r'non[ -]?ecc|nicht[ -]?ecc|unregistered|no ecc|zonder ecc','',text)
    if _NON_RAM.search(title) or _BAD_DIMM.search(text) or _accessory_only(title,_RAM_ACCESSORY):return False
    if spec.form=='DIMM' and _SO.search(text):return False
    if spec.form=='SODIMM':
        if _DESKTOP.search(title) or (re.search(r'\bdimms?\b',title,re.I) and not _SO.search(title)):return False
        if strict and not _SO.search(text):return False
    generations=_GENERATION.findall(title) or _GENERATION.findall(text)
    if not generations or set(generations)!={spec.generation[-1:]}:return False
    pairs=[(int(n),int(g)) for n,g in re.findall(r'(?<!\d)([1248])\s*x\s*(\d{1,4})\s*gi?b',text)]
    if not (re.search(rf'(?<!\d){spec.target}\s*gi?b\b',text) or any(n*g==spec.target for n,g in pairs)):return False
    if pairs and not all(g*n==spec.target and (not spec.sticks or n==spec.sticks) for n,g in pairs):return False
    if strict and spec.sticks and not pairs:
        per=spec.target//spec.sticks
        if not (re.search(rf'\b{per}\s*gi?b\b',text) and re.search(rf'\b(?:{spec.sticks}\s*(?:sticks?|modules?|riegel|stuks?)|anzahl module\s*{spec.sticks})\b',text)):return False
    return True


def sites(spec):
    query=spec.keywords()
    paired=(f'{spec.sticks}x{spec.target//spec.sticks}GB {spec.generation}'+(' SODIMM' if spec.form=='SODIMM' else '')
            if spec.ram and spec.sticks else query)
    for site,(country,host,path) in _SITES.items():
        if spec.region not in ('EU','WORLD',country):continue
        if spec.condition=='new' and site in _MARKETS:continue
        if spec.condition=='used' and site not in _MARKETS:continue
        word=paired if site in _MARKETS else query
        if site=='markt' and spec.ram:path='/l/computers-en-software/ram-geheugen/q/{}/'
        terms=[word,query] if site in _MARKETS else [word]
        # Search beyond a single wording. Sellers often omit total size, a kit
        # count, or the brand. Include the desktop module format where known.
        if spec.ram and site in _MARKETS and spec.form=='DIMM':
            terms.append(f'{spec.generation} UDIMM {spec.target}GB')
        for term in dict.fromkeys(terms):
            encoded=quote_plus(term.lower())
            if site=='klein':encoded=re.sub(r'[^a-z0-9]+','-',term.lower()).strip('-')
            if encoded:yield site,country,'https://'+host+path.format(encoded),term
        if spec.ram and site=='klein':
            yield site,country,'https://'+host+'/s-pc-zubehoer-software/'+re.sub(r'[^a-z0-9]+','-',query.lower())+'/k0c225',query
        if spec.ram and site=='markt':
            yield site,country,'https://'+host+path.format(quote_plus(query.lower()))+'p/2/',query
    countries=['FR','IT','ES'] if spec.region in ('EU','WORLD') else [spec.region]
    for code in countries:
        if code in _STORES and spec.condition!='used':
            yield 'store',code,'https://www.amazon.'+_STORES[code]+'/s?k='+quote_plus(query),query


def _node(node,sel):
    e=node.select_one(sel)
    return short(e.get_text(' ',strip=True),170) if e else ''


def cards(site,country,url,html,spec):
    doc=BeautifulSoup(html,'html.parser')
    selectors={'klein':'article','markt':'li.hz-Listing','idealo':'[data-testid="result-item"]',
               'store':'[data-component-type="s-search-result"][data-asin]'}
    for node in doc.select(selectors.get(site,'a.productBox[href*="/product/"]'))[:90]:
        text=short(node.get_text(' ',strip=True),600)
        if site=='klein':
            a=node.select_one('a[href^="/s-anzeige/"]')
            title=_node(node,'h2,h3')
            price=next((x.get_text(' ',strip=True) for x in node.select('p') if '€' in x.get_text() and len(x.get_text())<50),'')
            if 'Gesuch' in text or 'Ankauf' in text:continue
        elif site=='markt':
            a=node.select_one('a[href^="/v/"]')
            title=_node(node,'[class*="ListingTitle_"],h2,h3')
            price=_node(node,'[class*="ListingPrice_"],.hz-Listing-price')
        elif site=='idealo':
            a=node.select_one('a[href*="/OffersOfProduct/"]')
            title=short(a.get_text(' ',strip=True)) if a else ''
            price=_node(node,'[data-testid="detailed-price-info-price"]')
        elif site=='store':
            asin=node['data-asin']
            if not re.fullmatch('[A-Z0-9]{10}',asin) or node.select_one('a[href*="/sspa/"]'):continue
            a=node.select_one(f'a[href*="/dp/{asin}"]')
            title=_node(node,'h2')
            price=_node(node,'.a-price .a-offscreen')
        else:
            a=node
            title=_node(node,'h2,h3,.product-name') or text.split('Capaciteit:')[0][:140]
            price=_node(node,'.price')
        if not a or not matches(spec,title,text):continue
        href=urljoin(url,'/dp/'+asin if site=='store' else a['href']).split('#')[0].split('?')[0]
        if not evidence._public_url(href) or urlsplit(href).hostname!=urlsplit(url).hostname:continue
        amount=listing._price(price) if re.search(r'[€$£]|EUR',price) else None
        if site in _MARKETS and not amount and not re.search('omschrijving|bieden|VB',text):continue
        yield dict(site=site,country=country,url=href,title=title,text=text,estimate=amount)


def _catalog(unit,spec):
    site,country,url,_=unit
    page=listing.fetch_html(url,timeout=7)
    if not page or urlsplit(page[0]).hostname!=urlsplit(url).hostname:return []
    return list(cards(site,country,*page,spec))


def _open_results(spec):
    rows=web_search.search(spec.keywords()+' '+spec.where+' price buy',limit=10,timeout=7)
    leads=[]
    for row in rows:
        if not evidence._public_url(row.get('url')):continue
        host=urlsplit(row['url']).hostname or ''
        country=host.split('.')[-1].upper()
        if country=='UK':country='GB'
        if country=='COM' and spec.region=='US':country='US'
        if spec.region!='WORLD' and not (country==spec.region or spec.region=='EU' and country in EU):continue
        if not matches(spec,row['title'],row['text']):continue
        leads.append(dict(site='search',country=country,url=row['url'],title=row['title'],text=row['text'],estimate=None))
    return leads


def parallel(items,worker,job,seconds,workers=4):
    pool=ThreadPoolExecutor(max_workers=workers)
    futures=[pool.submit(worker,x) for x in items]
    try:
        import time
        stop=time.monotonic()+seconds
        pending=set(futures)
        while pending and time.monotonic()<stop:
            if job.get('cancel'):raise InterruptedError()
            _,pending=wait(pending,timeout=.18)
        return [task.result() for task in futures if task.done() and not task.cancelled() and not task.exception() and task.result()]
    finally:
        pool.shutdown(wait=False,cancel_futures=True)


def discover(spec,job):
    units=list(sites(spec))
    job['stage']='Searching retailers and marketplaces · '+spec.where
    job['web']['queries']=list(dict.fromkeys([x[3] for x in units]+[spec.keywords()+' '+spec.where+' price buy']))
    batches=parallel(units+[None],lambda u:_catalog(u,spec) if u else _open_results(spec),job,18,5)
    unique={}
    for batch in batches:
        for card in batch:unique.setdefault(card['url'],card)
    job['web']['candidates']=len(unique)
    # Inspect the lowest advertised prices first, with room for each source and negotiable offers.
    ranked=sorted(unique.values(),key=lambda x:x['estimate'] or float('inf'))
    selected=[];groups={}
    for card in ranked:
        group=(card['site'],card['country'])
        if groups.get(group,0)>=(6 if card['site'] in _MARKETS else 2):continue
        groups[group]=groups.get(group,0)+1
        selected.append(card)
    return selected[:22]
