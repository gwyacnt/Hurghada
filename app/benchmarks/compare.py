#!/usr/bin/python3
"""Matched, tool-free single-turn evaluation. No chat database or account secrets are read."""
import argparse, csv, gzip, hashlib, io, json, os, random, re, subprocess, sys, time, urllib.request
from pathlib import Path
from statistics import median
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import localtools
os.umask(0o077)
CORPORA={
 'gsm8k.jsonl':('https://raw.githubusercontent.com/openai/grade-school-math/3101c7d5072418e28b9008a6636bde82a006892c/grade_school_math/data/test.jsonl','3730d312f6e3440559ace48831e51066acaca737f6eabec99bccb9e4b3c39d14'),
 'humaneval.jsonl.gz':('https://raw.githubusercontent.com/openai/human-eval/b9453e8f1865df0a0057a1383767caa400acfbcf/data/HumanEval.jsonl.gz','b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef')}
TASKS=[
 ('chat-context','In this short project note, revision A calls the server Atlas on port 8080. Revision B renames it Moss and changes only the port to 8123. Revision C retires the earlier port and moves the server to the west office without renaming it. What are the final name, port number, and office? Return a JSON array, in that order. Use lowercase for the office direction only.', ['Moss',8123,'west']),
 ('chat-dutch','Convert this Dutch schedule into a JSON array of 24-hour times as HH:MM in chronological order, same day. "Om kwart over negen begint de les. Na de lunch, om half drie, volgt de toets. Het kantoor sluit om kwart voor zes in de avond." Return only JSON.', ['09:15','14:30','17:45']),
 ('work-finance','A spreadsheet tracks net amounts in cents. Invoices: A 12000, B 7500, C 10600. Cash receipts: A 3500, A 4500, B 7500, C 300. Credit notes: C 600. Return remaining balances for A, B and C, then the total, as a JSON array of integers in cents.',[4000,0,9700,13700]),
 ('work-table','Count distinct active project records by team after keeping the row with the largest revision per ID. Data (id,revision,team,status): 12,1,North,active | 5,2,West,paused | 6,1,West,active | 5,1,North,active | 8,2,North,active | 12,3,West,active | 8,1,North,paused. Return a JSON array of two integers, North then West.', [1,2]),
 ('work-schedule','The server boots at 18:02 with a valid phone wake claim. The idle threshold is 20 minutes. Last touch was 18:09. A job ran 18:11 through 18:24. Its completion counts as activity. Background polls run every minute and do not count as activity. No one logs in. Return only the earliest shutdown time, as a quoted JSON string in HH:MM format.', '18:44'),
 ('code-python','Write one Python function latest(rows) that returns a dict mapping each id to the value from its highest integer revision. Rows are (id, revision, value) tuples. Later rows win ties. Must accept an iterator and handle negative revisions. Return only a complete Python function.', "assert latest(iter([('a',-3,1),('a',-1,4),('b',0,8),('a',-1,9),('b',-2,2)]))=={'a':9,'b':8}\nassert latest(iter([]))=={}"),
 ('code-paths','Write a Python function clean_path(path) for POSIX ZIP members. Return None for absolute paths, backslashes, NUL, drive prefixes, or any component equal to two dots. Otherwise remove repeated slashes and single-dot components and return the normalized relative path, or None if empty. Return Python code only, with needed imports.',r"""assert clean_path('a//./b')=='a/b'
assert clean_path('/etc') is None and clean_path('x/../y') is None and clean_path('x\\y') is None
assert clean_path('C:foo') is None and clean_path('D:/a') is None and clean_path('') is None
assert clean_path('a/b..c')=='a/b..c' and clean_path('./.') is None and clean_path('a\x00b') is None"""),
 ('code-merge','Write Python function merge(old, incoming). Both arguments are lists of dicts with string id keys. Return a new list preserving all old entries and their order. Append only the first entry for each entirely new id from incoming in order. Never change either input. Return just runnable Python code.',"""a=[{'id':'x','v':4}];b=[{'id':'x','v':2},{'id':'y','v':1},{'id':'y','v':3},{'id':'z'}]
assert merge(a,b)==[{'id':'x','v':4},{'id':'y','v':1},{'id':'z'}]
assert a==[{'id':'x','v':4}] and len(b)==4 and merge([],[])==[]""")]

def corpus(root,name):
    url,digest=CORPORA[name];path=root/'corpus'/name
    if not path.exists():
        path.parent.mkdir(parents=True,exist_ok=True)
        with urllib.request.urlopen(url,timeout=60) as r:path.write_bytes(r.read())
    assert hashlib.sha256(path.read_bytes()).hexdigest()==digest
    with (gzip.open(path) if name.endswith('.gz') else path.open('rb')) as fh:
        return [json.loads(l) for l in fh]

# Synthetic continuation trials. No account data or private prompts are required.
def continuations():
    specs=[
      ('chat-room',26,["The room for Kestrel is Birch at 10:30.", "Kestrel moves to Cedar. The time stays the same."],
       'Where and when is Kestrel now? Return only a JSON array with room and HH:MM.', ['Cedar','10:30']),
      ('chat-train',92,["I hold ticket R-214 for Elm to Lane, seat 12A.", "For ticket R-214 only, change Lane to Dune and keep the seat.", "The carrier has reassigned seat 9B to ticket R-214."],
       'What are the remaining departure, destination and final seat for my ticket R-214? Give a JSON array of those three strings.', ['Elm','Dune','9B']),
      ('chat-time',280,["The next Fenn meeting starts 09:40 local time, lasts 50 minutes, and has two breaks of 5 minutes each already included in that duration.", "The Fenn meeting now starts 25 minutes later. Its length stays the same.", "The Fenn meeting has a 15 minute Q&A added at the end. There are no further changes."],
       'When does the Fenn meeting finish? Respond only with a quoted JSON time HH:MM.', '11:10'),
      ('work-stock',29,["The opening stock of unit P93 is 51. We reserve 12 for a project.", "We receive 18 additional P93 units. Three of the new units fail inspection and cannot be sold."],
       'How many unreserved P93 units remain available for sale? Return a JSON integer.',54),
      ('work-pay',68,["Account W27 balance is 11500 cents at opening.", "Credit W27 by 3250 cents, then debit it by 4500 cents.", "The W27 debit was overstated by 900 cents. Reverse just the excess."],
       'Return the final W27 balance in cents, as a JSON integer. A credit adds to the balance.',11150),
      ('work-audit',183,["The project Lark has three departments. Their budget in dollars is Ops 1250, Eng 1600, Art 1000.", "Lark spending in dollars is Ops 1250, Eng 1750, Art 1100.", "Correction for Lark: Art spent 990 dollars. An additional 40 dollars of Ops spending was posted."],
       'For Lark, list only over-budget departments alphabetically, with their final overrun in dollars. Return a JSON array of [name, overrun] arrays.',[['Eng',150],['Ops',40]]),
      ('code-names',140,["The chosen function is labels(rows). Each row is an (id, label) tuple. Return labels in input order, dropping empty strings.", "For labels(rows), strip whitespace first. Remove exact duplicates after stripping. Keep the first occurrence and do not change case."],
       'Implement the agreed labels function in Python. Return only runnable code.',"assert labels(iter([(2,'  '),(1,'Sun '),(2,'Moon'),(3,' Sun'),(4,'sun')]))==['Sun','Moon','sun'] and labels([])==[]"),
      ('code-fold',320,["Define Python totals(records). Each record is a (name, cents, status) tuple. Return a dict of signed cents by name, ignoring pending records.", "For totals, only posted and refund count. Refunds always reduce the total by the absolute amount. Posted amounts are already signed.", "Keep zero totals and preserve original name capitalization in totals."],
       'Implement totals as agreed in our earlier notes. Return only runnable Python code.',"assert totals(iter([('A',20,'posted'),('B',3,'pending'),('A',20,'refund'),('C',-7,'refund'),('c',-1,'posted'),('D',3,'draft')]))=={'A':0,'C':-7,'c':-1} and totals([])=={}"),
      ('code-window',480,["Implement Python function windows(values, width). The result is a list of tuples for each adjacent, overlapping window. Discard incomplete trailing windows.", "For windows, width is always an integer. Return [] when width is less than 1. Accept any finite iterable, including a generator.", "The windows function must keep duplicate values, leave original lists unchanged, and return [] on empty input."],
       'Please finish the windows implementation based on all the earlier decisions. Output only executable Python code with any imports.',"a=[1,2,2,3];assert windows(iter(a),2)==[(1,2),(2,2),(2,3)] and windows([],1)==[] and windows([1],2)==[] and windows([3],0)==[] and windows(a,1)==[(1,),(2,),(2,),(3,)] and a==[1,2,2,3]")]
    for name,length,notes,question,target in specs:
        rng=random.Random(name)
        rows=[f"Record {i+1}: batch {rng.randrange(110,980)} passed routine quality review at station {rng.randrange(10,99)}." for i in range(length)]
        for idx,note in enumerate(notes):
            rows[int((idx+.45)*length/len(notes))]=note
        yield 'Follow-up', name, "Earlier project notes in time order:\n"+"\n".join(rows)+"\n\n"+question,target

def cases(root):
    for typ,fn in [('GSM8K','gsm8k.jsonl'),('HumanEval','humaneval.jsonl.gz')]:
        rows=corpus(root,fn)
        for i in random.Random(61216).sample(range(len(rows)),8):
            row=rows[i]
            if typ=='GSM8K':
                yield typ,str(i),row['question']+'\nReturn only the final numeric answer without units or explanation.',row['answer'].split('####')[-1].strip()
            else:
                yield typ,str(i),'Complete this Python function. Return the entire runnable function, including any needed imports. No tests, comments or explanation.\n'+row['prompt'],row['test']+'\ncheck('+row['entry_point']+')'
    for k,q,target in TASKS:yield 'Practical',k,q,target
    yield from continuations()

def score(group,name,text,target):
    text=text.strip()
    if group=='GSM8K':return text.replace(',','').strip().rstrip('.')==target.replace(',','')
    code=re.search(r'```(?:python|py|json)?\s*\n(.*?)```',text,re.S)
    if code:text=code[1].strip()
    if group=='HumanEval' or name.startswith('code-'):
        try:
            assert localtools.run_python(text+'\n\n'+target+'\nprint("BENCH_OK")',timeout=6).strip().endswith('BENCH_OK')
            return True
        except Exception:return False
    try:return json.loads(text)==target
    except Exception:return False

def sol(prompt,work,exe):
    start=time.monotonic()
    p=subprocess.run([exe,'exec','--ephemeral','--ignore-user-config','--skip-git-repo-check','-s','read-only','-m','gpt-6.1-sol','-c','model_reasoning_effort="medium"','-C',str(work/'empty'),'--json','-'],input=prompt,capture_output=True,timeout=190,text=True)
    events=[json.loads(line) for line in p.stdout.splitlines() if line.startswith('{')]
    if p.returncode:raise RuntimeError('Codex request was not successful')
    out=[e['item'] for e in events if e['type']=='item.completed']
    if any(item['type'] not in ['agent_message','reasoning'] for item in out):raise RuntimeError('A tool was used during the trial')
    answer=[x['text'] for x in out if x['type']=='agent_message'][-1]
    usage=[e['usage'] for e in events if e['type']=='turn.completed'][-1]
    return answer,usage,round(time.monotonic()-start,3)
def local(prompt,who):
    cfg=(ROOT/'engine/config.json')
    profile,_,effort=who.partition('-')
    if cfg.resolve().stem!=profile:raise RuntimeError('The selected model changed.')
    settings=json.loads(cfg.read_bytes())
    body={'model':settings['model'],'messages':[{'role':'user','content':prompt}],'temperature':0,'max_tokens':1200,'stream':False,**settings.get('extra_body',{})}
    if effort:
        body.pop('chat_template_kwargs',None)
        body.update(reasoning_effort=effort,max_tokens=4096)
    from features import engine_request
    start=time.monotonic()
    with engine_request('chat/completions',240,body) as r:
        if r.status_code!=200:raise RuntimeError('Model returned HTTP '+str(r.status_code))
        res=r.json()
    u=res.get('usage',{})
    return res['choices'][0]['message']['content'] or '',{'input_tokens':u.get('prompt_tokens'),'output_tokens':u.get('completion_tokens'),'reasoning_output_tokens':(u.get('completion_tokens_details') or {}).get('reasoning_tokens'),'finish':res['choices'][0].get('finish_reason')},round(time.monotonic()-start,3)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('model',choices=['llama','gyro','qwen4','sol','qwen4-low','qwen4-high'])
    parser.add_argument('--work',type=Path,required=True)
    parser.add_argument('--codex',default='codex')
    args=parser.parse_args()
    root=args.work.resolve();(root/'empty').mkdir(parents=True,exist_ok=True)
    f=root/(args.model+'.jsonl')
    done={(d['group'],d['case']) for d in [json.loads(l) for l in f.read_text().splitlines()]} if f.exists() else set()
    for group,name,question,target in cases(root):
        if (group,name) in done:continue
        prompt='This is a closed-book test. Do not use any tools, external files, web search, code execution or references. Follow the requested output format exactly.\n\n'+question
        answer,usage,seconds=sol(prompt,root,args.codex) if args.model=='sol' else local(prompt,args.model)
        passed=score(group,name,answer,target)
        row={'group':group,'case':name,'correct':passed,'seconds':seconds,'usage':usage,'answer':answer,'prompt_sha256':hashlib.sha256(prompt.encode()).hexdigest()}
        with f.open('a') as out:out.write(json.dumps(row,ensure_ascii=False)+'\n')
        print(args.model,group,name,passed,seconds,usage.get('output_tokens'),flush=True)
if __name__=='__main__':main()
