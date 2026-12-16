"""Supplemental local-only data analysis trials using the real app and synthetic cases."""
from pathlib import Path
import argparse, contextlib, json, os, sys, tempfile, time
from compare import cases,score,ROOT
import chat,features as f

def run(model,work):
    selected,_,effort=model.partition('-')
    if (ROOT/'engine/config.json').resolve().stem!=selected:raise SystemExit('Select the matching model first.')
    work.mkdir(parents=True,exist_ok=True)
    path=work/(model+'-assisted.jsonl')
    done={json.loads(x)['case'] for x in path.read_text().splitlines()} if path.exists() else set()
    with tempfile.TemporaryDirectory(dir=work) as temp:
        # Keep test chat state and all tool results separate from the personal workspace.
        chat.DB=Path(temp)/'fixture.sqlite'
        f.ARCHIVE=Path(temp)/'empty'
        f.TOOLS={'python':f.TOOLS['python']}
        f.GENERATED=Path(temp)/'results'
        f.GENERATED.mkdir()
        chat.init()
        with contextlib.closing(chat.connect()) as c:
            with c:c.execute("INSERT INTO preferences VALUES('effort',?)",(json.dumps(effort or 'off'),))
            for group,name,question,target in cases(work):
                if not name.startswith('work-') or name in done:continue
                if (ROOT/'engine/config.json').resolve().stem!=selected:raise RuntimeError('Model switched during test.')
                start=time.monotonic()
                ticket=chat.begin(c,{'text':question,'mode':'analysis','tools':True,'max_tokens':4096 if effort else 1200,'_desktop':False})
                job=chat.jobs[ticket['job']]
                while not job['done']:
                    if time.monotonic()-start>720:raise RuntimeError('Timeout during '+name)
                    time.sleep(.1)
                row={'case':name,'correct':not job.get('error') and score(group,name,job['text'],target),
                     'seconds':round(time.monotonic()-start,3),'tools':job['tools'],'usage':job.get('usage'),'error':bool(job.get('error'))}
                with path.open('a') as file:file.write(json.dumps(row)+'\n')
                print(name,row['correct'],row['tools'],row['seconds'],row['usage'],flush=True)
if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model',choices=['llama','gyro','qwen4','qwen4-low','qwen4-high'])
    parser.add_argument('--work',type=Path,required=True)
    a=parser.parse_args()
    run(a.model,a.work.resolve())
