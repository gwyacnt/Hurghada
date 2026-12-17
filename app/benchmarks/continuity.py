"""Small synthetic history check, separate from the matched benchmark.
The local run uses the real desktop prompt builder and an isolated SQLite file.
The optional hosted run submits only a synthetic transcript to a signed-in CLI.
"""
import argparse, contextlib, hashlib, json, os, tempfile, time
from pathlib import Path
from compare import ROOT,score,sol

CASES=[
 ('chat-trip',4,'For the Rowan trip I reserved the 12:48 train on platform 6, seat 27A.',
  'The Rowan departure is now 8 minutes earlier. The seat is now 16C. The platform is unchanged.',
  'When do I leave for Rowan, on what platform and in which seat? Respond only with a JSON array of three strings, with the time in HH:MM and the platform as digits.',
  ['12:40','6','16C']),
 ('chat-date',43,'For the Juniper visit the next call is Thursday at 15:10 and will last 35 minutes. We need five minutes for notes after the call.',
  'Move the Juniper visit one day later and start 15 minutes earlier. Keep the same duration and notes time.',
  'Which day is the Juniper visit, and when will the notes finish? Respond only with a JSON array of day name and HH:MM.',['Friday','15:35']),
 ('work-credit',5,'Order Pepperlake starts at 14590 cents including 250 cents shipping. Discount merchandise by 10 percent. Do not discount shipping.',
  'For Pepperlake apply 1200 cents of store credit after the discount.',
  'Give the remaining Pepperlake balance in cents, as a JSON integer.',11956),
 ('work-table',31,'The Copperline budget is 6200. Allocate 750 for tax, 820 to transport and 1650 to parts. Everything left is cash.',
  'Revise the Copperline transport amount to 940 and reduce the parts allocation by 6 percent. Keep everything else as agreed.',
  'Return a JSON object with the revised Copperline amounts for tax, transport, parts and cash, using those exact lowercase keys.',
  {'tax':750,'transport':940,'parts':1551,'cash':2959}),
 ('code-sort',80,'The function normalize_ids(items) accepts an iterable of strings. Strip spaces, drop empty strings and remove duplicates case-insensitively. Preserve the first spelling and the order seen.',
  'The normalize_ids tests now include generators and Unicode. Use casefold, not lower.',
  'Write the agreed normalize_ids function. Return only runnable Python code.',
  "assert normalize_ids(iter([' A ','a','ß','SS','B','  ']))==['A','ß','B']\nassert normalize_ids([])==[]"),
 ('code-table',225,'The merge_prices(rows) function accepts tuples (sku, revision, cents). Keep the highest revision for each sku. On equal revisions the last row wins. A final None price means delete that sku. Return a dictionary of surviving sku to cents.',
  'The merge_prices function must handle negative revisions, free items and input iterators. Deletions can be superseded by a later revision.',
  'Write merge_prices according to the agreed rules. Provide only a complete Python function.',
  "assert merge_prices(iter([('a',1,50),('a',1,None),('a',0,1),('z',-3,0),('x',7,None),('x',8,3),('x',8,4)]))=={'z':0,'x':4}\nassert merge_prices([])=={}"),
 ('code-range',530,'For the migration utility write collapse_ranges(values). It receives an iterable of minute indices. Combine consecutive integers into inclusive ranges. Return a sorted list of two-element tuples. Ignore duplicates.',
  'For collapse_ranges ignore negative indices, ignore booleans and noninteger inputs, and keep zero. One element becomes a pair with equal endpoints.',
  'Implement the final collapse_ranges specification. Only Python code, including any needed imports.',
  "assert collapse_ranges(iter([9,4,0,9,False,True,'3',3,-1,2.0,8]))==[(0,0),(3,4),(8,9)]\nassert collapse_ranges([])==[]\nassert collapse_ranges([True,False])==[]")
]

def cases():
    for key,n,initial,revision,q,target in CASES:
        history=[('user',initial),('assistant','I recorded the original requirements.')]
        for i in range(n):
            if i==n//2:
                history.extend([('user',revision),('assistant','I recorded the revision for that item.')])
            animal=('badger','owl','dolphin','rabbit','koala','crow','quail','finch')[i%8]
            colour=('green','orange','blue','red','silver','amber','gold')[i%7]
            history.extend([
                ('user',f'Check the unrelated field notebook entry {i+1}. The {colour} tag identifies a {animal}. At station {i%13+1}, {2+i%9} observations were logged in the morning and {i%4+1} later in the day. What is the daily total?'),
                ('assistant',f'Entry {i+1} covers the {animal} with the {colour} tag at station {i%13+1}. The morning and afternoon observations add up to {3+i%9+i%4} in total. I have kept that count separate from all other records.')])
        history.append(('user',q))
        text='\n\n'.join(r+': '+t for r,t in history)
        yield key,history,text,target

def run_local(history,work):
    import chat,importer,features
    if (ROOT/'engine/config.json').resolve().stem!='qwen4' or not features.online():
        raise SystemExit('Start Qwen4 in the desktop first.')
    with tempfile.TemporaryDirectory(dir=work) as td:
        chat.DB=Path(td)/'test.sqlite'
        chat.init()
        with contextlib.closing(chat.connect()) as conn:
            cid=chat.uid()
            with conn:
                conn.execute("INSERT INTO chats VALUES(?,?,?,?,?,'local',NULL)",(cid,'Synthetic',None,1,1))
                conn.execute("INSERT INTO preferences VALUES('effort',?)",(json.dumps('low'),))
                for role,content in history[:-1]:importer.append(conn,cid,role,content)
            start=time.monotonic()
            ticket=chat.begin(conn,{'id':cid,'text':history[-1][1],'tools':False,'web':'off','_desktop':False})
            job=chat.jobs[ticket['job']]
            while not job['done']:
                if time.monotonic()-start>600:raise RuntimeError('Model timeout')
                time.sleep(.05)
            return job['text'],job.get('usage') or {},round(time.monotonic()-start,3),{
                'windowed':job.get('windowed',False),'recall':job.get('recall',False),'error':bool(job.get('error'))}

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model',choices=['qwen4-low','sol','count'])
    parser.add_argument('--work',type=Path,required=True)
    parser.add_argument('--codex',default='codex')
    args=parser.parse_args()
    work=args.work.resolve()
    (work/'empty').mkdir(parents=True,exist_ok=True)
    path=work/(args.model+'-continuity.jsonl')
    done={json.loads(line)['case'] for line in path.read_text().splitlines()} if path.exists() else set()
    if args.model=='count':
        import tiktoken
        codec=tiktoken.get_encoding('o200k_base')
    for key,history,text,target in cases():
        if key in done:continue
        sha=hashlib.sha256(text.encode()).hexdigest()
        if args.model=='count':
            print(key,len(codec.encode_ordinary(text)),sha)
            continue
        if args.model=='sol':
            prompt='Use only the synthetic transcript below. Do not use any tools, external files, web search, code execution or references. Respond to the last user turn, following its format exactly.\n\n'+text
            answer,counts,seconds=sol(prompt,work,args.codex)
            usage={'input':counts.get('input_tokens'),'output':counts.get('output_tokens'),'cache':counts.get('cached_input_tokens'),'reasoning':counts.get('reasoning_output_tokens')}
            extra={}
        else:
            answer,usage,seconds,extra=run_local(history,work)
        row=dict(case=key,sha256=sha,passed=not extra.get('error') and score('Follow-up',key,answer,target),seconds=seconds,usage=usage,**extra)
        with path.open('a') as f:f.write(json.dumps(row)+'\n')
        print(key,row['passed'],seconds,usage,extra,flush=True)
if __name__=='__main__':main()
