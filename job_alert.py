"""BOESL Overseas Smart Job Alert — public official sources, no paid API."""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, date, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup

TZ = ZoneInfo('Asia/Dhaka')
ROOT = Path(__file__).resolve().parent
STATE = ROOT / 'data' / 'history.json'
OEP = 'https://www.oep.gov.bd/job-circulars'
NOTICE = 'https://boesl.portal.gov.bd/pages/notices'
BRMS = 'https://brms.boesl.gov.bd/'
HOSTS = {'www.oep.gov.bd', 'oep.gov.bd', 'boesl.portal.gov.bd', 'boesl.gov.bd', 'brms.boesl.gov.bd'}
TRANS = str.maketrans('০১২৩৪৫৬৭৮৯', '0123456789')
PRIORITY = re.compile(r'electrical|electronics|\beee\b|engineer|logistics|supply chain|warehouse|operations?|production|manufactur|procurement|maintenance|supervisor|manager|facility|বিদ্যুৎ|ইলেকট্রিক|ইলেকট্রনিক|প্রকৌশল|সুপারভাইজার|লজিস্টিক|গুদাম|ম্যানেজার', re.I)
RECRUIT = re.compile(r'নিয়োগ|নিয়োগ|কর্মী.{0,35}নিবন্ধন|recruitment|job circular|job vacancy', re.I)
EXCLUDE = re.compile(r'নির্বাচিত.{0,20}তালিকা|শর্টলিস্ট|shortlist|ইন্টারভিউ|interview|ফ্লাইট|flight|arrival report|job offer notice file|নিয়োগ পরীক্ষার ফল|নিয়োগ পরীক্ষার ফল|সার্ভিস চার্জ.{0,25}পুননির্ধারণ', re.I)
SESSION = requests.Session()
SESSION.headers['User-Agent'] = 'BOESL-Overseas-Alert/1.0 (public recruitment monitoring)'
UNKNOWN = 'মূল বিজ্ঞপ্তিতে যাচাই করুন'

class SourceError(RuntimeError): pass
class DeliveryUncertain(RuntimeError): pass

@dataclass
class Job:
    source: str
    url: str
    title: str
    country: str = ''
    employer: str = ''
    reference: str = ''
    published: str = ''
    start: str = ''
    deadline: str = ''
    vacancies: str = ''
    salary: str = ''
    posts: list = field(default_factory=list)
    terms: list = field(default_factory=list)
    pdf: str = ''
    expired: bool = False

def tidy(s, n=220):
    return ' '.join(str(s or '').split())[:n]

def norm(s):
    s = unicodedata.normalize('NFKC', str(s or '')).translate(TRANS).casefold()
    return ''.join(c for c in s if unicodedata.category(c)[0] in 'LNM')

def date_value(s):
    s = str(s or '').translate(TRANS).strip()
    for pattern, fmt in [(r'\b\d{4}-\d{2}-\d{2}\b', '%Y-%m-%d'), (r'\b\d{1,2}[-/]\d{1,2}[-/]\d{4}\b', '%d-%m-%Y'), (r'\b\d{1,2}\s+[A-Za-z]+\s+\d{4}\b', '%d %b %Y')]:
        m = re.search(pattern, s)
        if m:
            for f in (fmt, '%d %B %Y'):
                try: return datetime.strptime(m.group().replace('/', '-'), f).date()
                except ValueError: pass
    return None

def safe_url(base, raw, pdf=False):
    if not raw: return ''
    try:
        p = urlsplit(urljoin(base, str(raw)))
        host = (p.hostname or '').lower()
        official_pdf = pdf and host == 'objectstorage.ap-dcc-gazipur-1.oraclecloud15.com' and '/office-boesl/' in p.path and p.path.lower().endswith('.pdf')
        if p.scheme != 'https' or p.username or p.password or p.port not in (None, 443) or not (host in HOSTS or official_pdf): return ''
        if len(p.path)>1000 or any(c.isspace() for c in p.path): return ''
        if host == 'oep.gov.bd': host='www.oep.gov.bd'
        if host == 'boesl.gov.bd': host='boesl.portal.gov.bd'
        return urlunsplit(('https',host,p.path.rstrip('/') or '/', '', ''))
    except ValueError: return ''

def get(url):
    for _ in range(4):
        for attempt in range(3):
            try:
                response = SESSION.get(url, timeout=(15, 35), allow_redirects=False)
                if response.status_code in (429,500,502,503,504) and attempt<2:
                    time.sleep(2 ** (attempt+1)); continue
                break
            except (requests.ConnectionError,requests.Timeout):
                if attempt==2: raise
                time.sleep(2 ** (attempt+1))
        if response.is_redirect:
            raw=urljoin(url,response.headers.get('Location',''))
            if not safe_url(url,raw): raise SourceError('untrusted redirect')
            url=raw; continue
        response.raise_for_status()
        if len(response.content)>8_000_000: raise SourceError('oversize response')
        return BeautifulSoup(response.text,'html.parser')
    raise SourceError('too many redirects')

def lines(soup): return [tidy(s,1800) for s in soup.stripped_strings if tidy(s)]

def field_value(ls, label):
    for i,s in enumerate(ls):
        if s.casefold().rstrip(':') == label.casefold():
            if i+1<len(ls): return tidy(ls[i+1],180)
        if s.casefold().startswith(label.casefold()+' ') or s.casefold().startswith(label.casefold()+':'):
            return tidy(s[len(label):].lstrip(' :'),180)
    return ''

def oep_links(soup):
    out=set()
    for a in soup.find_all('a',href=True):
        u=safe_url(OEP,a['href'])
        if u and re.fullmatch(r'/job-circulars/[^/]+',urlsplit(u).path) and 'www.oep.gov.bd'==urlsplit(u).hostname: out.add(u)
    return out

def collect_oep_index(fetch=get):
    first=fetch(OEP); found=oep_links(first)
    text=first.get_text(' ',strip=True)
    count=re.search(r'Showing\s+\d+\s*[–—-]\s*(\d+)\s+of\s+(\d+)\s+circulars',text,re.I)
    if not count:
        if re.search(r'No (?:job )?circulars found|No circulars available',text,re.I): return set()
        raise SourceError('OEP pagination/empty state not recognized')
    shown,total=map(int,count.groups())
    if total==0: return set()
    if shown<1 or total>240 or not found: raise SourceError('OEP index incomplete or over safe limit')
    for page in range(2,(total+shown-1)//shown+1):
        found.update(oep_links(fetch(OEP+'?page='+str(page))))
    if len(found)!=total: raise SourceError(f'OEP index count mismatch ({len(found)}/{total})')
    return found

def pdf_link(soup, base):
    for a in soup.find_all('a',href=True):
        u=safe_url(base,a['href'],pdf=True)
        if u and urlsplit(u).path.lower().endswith('.pdf'): return u
    return ''

def extract_terms(ls):
    labels=re.compile(r'শ্রম চুক্তি|চুক্তির মেয়াদ|চুক্তির মেয়াদ|কর্মঘন্টা|কর্মঘণ্টা|আবাসন|খাবারের ব্যয়|বিমান ভাড়া|বিমানভাড়া|ওভারটাইম|আবেদন ফি|সার্ভিস চার্জ|শিক্ষাগত যোগ্যতা|অভিজ্ঞতা|বয়স|বয়স|contract duration|accommodation|experience|education|application fee|service charge|age limit|working hours',re.I)
    out=[]
    for l in ls:
        if labels.search(l) and 6<len(l)<700 and not re.search(r'প্রতারণা|এসএমএস|কোনো অর্থ প্রদান|মোবাইল|ফোন:',l):
            s=tidy(l,240)
            if s not in out: out.append(s)
    return out[:6]

def parse_oep(soup,url):
    ls=lines(soup); alltext=' '.join(ls)
    agency=field_value(ls,'Recruiting agency')
    if not agency: raise SourceError('OEP agency missing')
    if not re.search(r'\bBOESL\b|\bRL0147\b|বোয়েসেল|বোয়েসেল',agency,re.I): return None
    h=soup.find('h1'); title=tidy(h.get_text(' ',strip=True) if h else '',300)
    ref=re.search(r'Circular No\.?\s*:\s*([A-Za-z0-9-]+)',alltext,re.I)
    if not title or not ref: raise SourceError('OEP title or circular identity missing')
    deadline=field_value(ls,'Application deadline')
    if not date_value(deadline): raise SourceError('OEP deadline missing')
    j=Job('OEP',url,title,country=field_value(ls,'Country'),employer=field_value(ls,'Employer'),reference=ref.group(1),published=field_value(ls,'Published on') or field_value(ls,'Publication date'),start=field_value(ls,'Application starts'),deadline=deadline,vacancies=field_value(ls,'Total vacancies'),expired=any(x.casefold()=='expired' for x in ls[:35]),pdf=pdf_link(soup,url))
    for h in soup.find_all(['h3','h4']):
        name=tidy(h.get_text(' ',strip=True),150)
        if not name or re.search(r'posts & requirements|job circular details|required documents|additional information',name,re.I): continue
        block=h.parent
        for _ in range(3):
            text=block.get_text(' ',strip=True)
            if re.search(r'Vacancies\s*:',text,re.I) and re.search(r'\bsalary\b',text,re.I): break
            if block.parent is None or block.parent.name in ('body','html'): break
            block=block.parent
        text=block.get_text(' ',strip=True)
        if len(text)>16000 or len(re.findall(r'Vacancies\s*:',text,re.I))!=1: continue
        vac=re.search(r'Vacancies\s*:\s*([\d,]+)',text,re.I)
        sal=re.search(r'(?:Monthly|Daily|Hourly|Weekly)?\s*salary\s*[:：]?\s*[\d,.]+(?:\s*[–—-]\s*[\d,.]+)?\s*[A-Z]{3}\b',text,re.I)
        if vac or sal:
            p=' | '.join(filter(None,[name,('পদ: '+vac.group(1)) if vac else '',tidy(sal.group(),100) if sal else '']))
            if p not in j.posts: j.posts.append(p)
    j.posts=j.posts[:10]; j.terms=extract_terms(ls)
    return j

def notice_rows(soup):
    rows=[]; table_count=0
    for tr in soup.find_all('tr'):
        cells=tr.find_all('td',recursive=False)
        if len(cells)<4: continue
        texts=[tidy(x.get_text(' ',strip=True),350) for x in cells]
        dates=[x for x in texts if re.fullmatch(r'[০-৯0-9]{1,2}[-/][০-৯0-9]{1,2}[-/][০-৯0-9]{4}',x)]
        if not dates: continue
        table_count+=1; title=texts[1]
        if not RECRUIT.search(title) or EXCLUDE.search(title): continue
        if not re.search(r'বিদেশ|সরকারিভাবে|বোয়েসেল|বোয়েসেল|কর্মী|জাপান|কোরিয়া|কোরিয়া|ব্রুনাই|জর্ডান|মালয়েশিয়া|মালয়েশিয়া|হংকং|eps|overseas|worker',title,re.I): continue
        link=next((u for a in tr.find_all('a',href=True) if (u:=safe_url(NOTICE,a['href'])) and re.fullmatch(r'/pages/(?:notices|news)/[^/]+',urlsplit(u).path)), '')
        if not link: raise SourceError('recruitment notice has no recognizable detail URL')
        rows.append(Job('BOESL Notice',link,title,published=dates[0]))
    if not table_count: raise SourceError('BOESL notice table not recognized')
    return rows

def brms_links(soup):
    links={u for a in soup.find_all('a',href=True) if (u:=safe_url(BRMS,a['href'])) and urlsplit(u).hostname=='brms.boesl.gov.bd' and re.fullmatch(r'/jobs/\d+',urlsplit(u).path)}
    if not links: raise SourceError('BRMS public job links absent; dynamic listing not supported')
    return links

def parse_brms(soup,url):
    ls=lines(soup); title=field_value(ls,'Job title') or field_value(ls,'Position')
    if not title:
        title=next((tidy(h.get_text(' ',strip=True),200) for h in soup.find_all(['h1','h2','h3','h4']) if h.get_text(' ',strip=True).casefold() not in ('job details','boesl','foreign recruitment') and h.get_text(' ',strip=True)), '')
    deadline=field_value(ls,'Application deadline') or field_value(ls,'Application last date') or field_value(ls,'Last date of application') or field_value(ls,'Deadline') or field_value(ls,'Closing date')
    if not title or not date_value(deadline): raise SourceError('BRMS title/deadline unavailable')
    return Job('BRMS',url,title,country=field_value(ls,'Country'),employer=field_value(ls,'Company'),published=field_value(ls,'Published on') or field_value(ls,'Published date'),deadline=deadline,salary=field_value(ls,'Salary'),vacancies=field_value(ls,'Vacancy'),terms=extract_terms(ls),pdf=pdf_link(soup,url),expired=any(x.casefold()=='expired' for x in ls))

def fingerprints(j):
    values=['url:'+j.url]
    if j.reference: values.append('ref:'+norm(j.reference))
    if j.pdf: values.append('pdf:'+j.pdf)
    if j.employer and j.title and date_value(j.deadline): values.append('identity:'+norm(j.employer)+'|'+norm(j.title)+'|'+str(date_value(j.deadline)))
    return {hashlib.sha256(v.encode()).hexdigest() for v in values}

def load_state(path=STATE):
    if not path.exists():
        if os.getenv('REQUIRE_DELIVERY_HISTORY')=='1': raise RuntimeError('Permanent history missing; refusing to reset baseline')
        return {'version':1,'sources':{},'seen':[]}
    try:
        s=json.loads(path.read_text(encoding='utf-8'))
        if s['version']!=1 or not isinstance(s['sources'],dict) or not isinstance(s['seen'],list) or not all(isinstance(x,str) and re.fullmatch(r'[a-f0-9]{64}',x) for x in s['seen']): raise ValueError()
        for v in s['sources'].values():
            if not isinstance(v,str) or not date_value(v): raise ValueError()
        return s
    except (OSError,ValueError,KeyError,TypeError): raise RuntimeError('History invalid; refusing delivery') from None

def save_state(s,path=STATE):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp'); temp.write_text(json.dumps(s,ensure_ascii=False,sort_keys=True,indent=2)+'\n',encoding='utf-8'); temp.replace(path)


def recovery_days():
    # Bounded recovery; default strict mode remains available for tests and manual use.
    return 2 if os.getenv("JOB_RECOVERY_DAYS") == "2" else 0

def publication_in_window(published, today):
    return published is not None and today - timedelta(days=recovery_days()) <= published <= today

def eligible(j,today):
    if j.expired: return False
    deadline=date_value(j.deadline); published=date_value(j.published)
    if deadline and deadline<today: return False
    if published and not publication_in_window(published,today): return False
    return bool(publication_in_window(published,today) or (not published and deadline and deadline>=today and j.source in ('OEP','BRMS')))

def select(jobs,state,source,today):
    seen=set(state['seen']); candidates=[]
    if source not in state['sources']:
        for j in jobs: seen.update(fingerprints(j))
        state['sources'][source]=today.isoformat(); state['seen']=sorted(seen)
        return []
    for j in jobs:
        ids=fingerprints(j)
        if ids & seen:
            seen.update(ids); continue
        if not eligible(j,today):
            seen.update(ids); continue
        candidates.append(j); seen.update(ids)
    pending=set().union(*(fingerprints(j) for j in candidates)) if candidates else set()
    state['seen']=sorted(set(state['seen']) | (seen-pending))
    return candidates

def plan_groups(collected,state,today):
    # Group aliases across all sources before committing any baseline or delivery.
    old_sources=set(state['sources'])
    seen=set(state['seen'])
    groups=[]
    for source,jobs in collected.items():
        for j in jobs:
            keys=fingerprints(j)
            overlaps=[g for g in groups if g[0]&keys]
            records=[(source,j)]
            for g in overlaps:
                keys.update(g[0]); records.extend(g[1]); groups.remove(g)
            groups.append((keys,records))
    pending=[]
    for keys,records in groups:
        if keys&seen:
            seen.update(keys); continue
        candidates=[j for source,j in records if (source in old_sources or (recovery_days() and date_value(j.published) and publication_in_window(date_value(j.published),today))) and eligible(j,today)]
        if candidates:
            best=max(candidates,key=lambda j:(bool(j.reference),bool(j.published),len(j.posts),bool(j.salary)))
            pending.append((best,keys))
        elif not any(date_value(j.published) and date_value(j.published)>today for _,j in records):
            seen.update(keys)
    for source in collected: state['sources'].setdefault(source,today.isoformat())
    state['seen']=sorted(seen)
    return pending

def priority(j): return bool(PRIORITY.search(' '.join([j.title,*j.posts])))

def render(j,now):
    out=['🌍 BOESL | নতুন বিদেশি নিয়োগ',now.strftime('%d-%b-%Y | %I:%M %p')+' (বাংলাদেশ সময়)', '',('⭐ ক্যারিয়ার-সংশ্লিষ্ট পদ থাকতে পারে' if priority(j) else 'নতুন সরকারি বিদেশি নিয়োগ'),j.title,'', 'দেশ: '+(j.country or UNKNOWN),'প্রতিষ্ঠান: '+(j.employer or UNKNOWN),'সার্কুলার নম্বর: '+(j.reference or UNKNOWN),'পদসংখ্যা: '+(j.vacancies or UNKNOWN),'বেতন: '+(j.salary or ('পদভিত্তিক নিচে' if j.posts else UNKNOWN)), 'প্রকাশ: '+(j.published or 'অজানা — পূর্ববর্তী স্ক্যানের পর প্রথম শনাক্ত'), 'আবেদন শুরু: '+(j.start or UNKNOWN),'শেষ সময়: '+(j.deadline or UNKNOWN)]
    if j.posts: out+=['','পদ ও বেতন:']+['• '+p for p in j.posts]
    if j.terms: out+=['','যোগ্যতা / সুবিধা / খরচ (উৎসের তথ্য):']+['• '+s for s in j.terms]
    tail=['','উৎস: '+j.source,'বিস্তারিত / আবেদন: '+j.url]
    if j.pdf and j.pdf!=j.url: tail+=['মূল PDF: '+j.pdf]
    tail+=['শর্ত, যোগ্যতা ও ফি মূল সরকারি বিজ্ঞপ্তিতে মিলিয়ে নিন। দালালকে অর্থ দেবেন না।']
    while len(('\n'.join(out+tail)).encode('utf-16-le'))//2>3900 and len(out)>15: out.pop()
    msg='\n'.join(out+tail)
    if len(msg.encode('utf-16-le'))//2>4096: raise RuntimeError('Report exceeds Telegram limit')
    return msg

def send(message):
    token=os.getenv('TELEGRAM_BOT_TOKEN','').strip(); chat=os.getenv('TELEGRAM_CHAT_ID','').strip()
    if not token or not chat: raise RuntimeError('Telegram secrets missing')
    for attempt in range(2):
        try: r=requests.post(f'https://api.telegram.org/bot{token}/sendMessage',json={'chat_id':chat,'text':message,'link_preview_options':{'is_disabled':True}},timeout=(10,35))
        except requests.RequestException: raise DeliveryUncertain('Telegram delivery uncertain; quarantined to prevent resend') from None
        try: data=r.json()
        except ValueError: raise DeliveryUncertain('Telegram response unreadable; quarantined') from None
        if r.ok and data.get('ok') is True: return
        if r.status_code==429 and attempt==0:
            delay=data.get('parameters',{}).get('retry_after',1)
            if isinstance(delay,int) and 0<=delay<=60: time.sleep(delay+1); continue
        if r.status_code>=500: raise DeliveryUncertain('Telegram server error; delivery uncertain')
        raise RuntimeError(f'Telegram HTTP {r.status_code}')

def collect(source,fetch=get):
    if source=='OEP':
        links=collect_oep_index(fetch); parser=parse_oep
    elif source=='BRMS':
        links=brms_links(fetch(BRMS)); parser=parse_brms
    else:
        try: rows=notice_rows(fetch(NOTICE))
        except (SourceError,requests.RequestException):
            rows=notice_rows(fetch(NOTICE+'/'))
        for j in rows:
            try: j.pdf=pdf_link(fetch(j.url),j.url)
            except (SourceError,requests.RequestException): pass
        return rows
    result=[]
    for url in sorted(links):
        j=parser(fetch(url),url)
        if j: result.append(j)
        time.sleep(.2)
    return result

def run(mode):
    if mode=='delivery-test':
        send('✅ BOESL Overseas Smart Job Alert | Telegram সংযোগ সফল। এটি পরীক্ষামূলক মেসেজ, চাকরির বিজ্ঞপ্তি নয়।'); print('Telegram delivery test accepted',flush=True); return 0
    now=datetime.now(TZ); state=load_state(); successes=0; failures=[]; collected={}
    for source in ('OEP','BOESL Notice','BRMS'):
        try: jobs=collect(source)
        except (SourceError,requests.RequestException,ValueError,TypeError,AttributeError) as e:
            print(f'::warning title=Source unavailable::{source}: {type(e).__name__}',flush=True); failures.append(source); continue
        successes+=1; print(f'SOURCE OK: {source}: {len(jobs)} BOESL records',flush=True)
        collected[source]=jobs
    if not successes:
        if mode=='live': send('⚠️ BOESL Job Alert: all official sources unavailable; new circulars cannot be verified.')
        print('ERROR: no usable source'); return 1
    pending=plan_groups(collected,state,now.date())
    if failures: print('::warning title=Limited BOESL coverage::Some official sources unavailable; no claim of complete coverage.',flush=True)
    if mode=='dry-run': print(f'DRY RUN: {len(pending)} new candidates; no state changes or Telegram'); return 0
    if mode=='baseline':
        for j,ids in pending: state['seen']=sorted(set(state['seen'])|ids)
        save_state(state); print(f'Baseline saved; sources OK: {successes}/3; failed: {failures}; no job messages',flush=True); return 0
    save_state(state)
    sent=0
    for j,ids in sorted(pending,key=lambda pair:(not priority(pair[0]),pair[0].deadline,pair[0].title)):
        if ids & set(state['seen']): continue
        try: send(render(j,now))
        except DeliveryUncertain:
            state['seen']=sorted(set(state['seen'])|ids); save_state(state); raise
        state['seen']=sorted(set(state['seen'])|ids); save_state(state); sent+=1; time.sleep(1.0)
    if not sent or failures:
        send(f'BOESL Job Alert | {now:%d-%b-%Y %I:%M %p} (BD)\nNew alerts: {sent}\nSources OK: {successes}/3\nউৎস: https://www.oep.gov.bd/job-circulars\nhttps://boesl.portal.gov.bd/pages/notices\nhttps://brms.boesl.gov.bd/\nরিপোর্ট: https://github.com/Shahin4L/bd-boesl-job-alert/actions\n' + ('Warning: unavailable: ' + ', '.join(failures) if failures else ('যাচাইকৃত উৎসে নতুন যোগ্য চাকরি পাওয়া যায়নি।' if not sent else 'Scan completed for checked sources.')))
    print(f'Telegram accepted: {sent}; sources OK: {successes}/3; failed: {failures}',flush=True)
    return 0

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['dry-run','live','delivery-test','baseline'],default='dry-run'); a=p.parse_args()
    try: return run(a.mode)
    except (RuntimeError,OSError) as e: print('ERROR: '+str(e),file=sys.stderr); return 1

if __name__=='__main__': sys.exit(main())
