#!/usr/bin/python3
"""Check prompt hashes, re-tokenize visible responses and aggregate local benchmark runs."""
import argparse, csv, hashlib, json
from pathlib import Path
from statistics import median
import tiktoken
from compare import cases

PREFIX="This is a closed-book test. Do not use any tools, external files, web search, code execution or references. Follow the requested output format exactly.\n\n"
GROUPS=['GSM8K','HumanEval','Practical','Follow-up']
def aggregate(work,names,strict=True):
    codec=tiktoken.get_encoding('o200k_base')
    prompts={(g,k):PREFIX+q for g,k,q,_ in cases(work)}
    results={}
    for model in names:
        rows=[json.loads(line) for line in (work/(model+'.jsonl')).read_text().splitlines()]
        keys=[(r['group'],r['case']) for r in rows]
        if len(set(keys))!=len(keys):raise ValueError("Duplicate trial")
        if strict and set(keys)!=set(prompts):raise ValueError("Trials not complete for "+model)
        for key,row in zip(keys,rows):
            prompt=prompts[key]
            if hashlib.sha256(prompt.encode()).hexdigest()!=row['prompt_sha256']:raise ValueError('Prompt mismatch')
            row['visible_in']=len(codec.encode_ordinary(prompt))
            row['visible_out']=len(codec.encode_ordinary(row['answer']))
        items={}
        for category in GROUPS+['Short','All','Chat','Work','Code']:
            r=[x for x in rows if category=='All' or x['group']==category or (category=='Short' and x['group']!='Follow-up') or x['case'].startswith(category.lower()+'-')]
            if not r:continue
            u=[x['usage'] for x in r]
            def total(key):
                vals=[x.get(key) for x in u]
                return sum(vals) if all(isinstance(v,int) for v in vals) else None
            items[category]=dict(n=len(r),passed=sum(x['correct'] for x in r),
                median_s=round(median(x['seconds'] for x in r),3),seconds=round(sum(x['seconds'] for x in r),3),
                visible_in=sum(x['visible_in'] for x in r),visible_out=sum(x['visible_out'] for x in r),
                native_in=total('input_tokens'),native_out=total('output_tokens'),cache=total('cached_input_tokens'),
                reasoning=total('reasoning_output_tokens'),median_out=median(x['visible_out'] for x in r),
                misses=[x['case'] for x in r if not x['correct']],cut=sum(x.get('finish')=='length' for x in u))
        results[model]=items
    return results

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work',type=Path,required=True)
    p.add_argument('names',nargs='+',choices=['llama','gyro','qwen4','sol','qwen4-low','qwen4-high'])
    a=p.parse_args()
    print(json.dumps(aggregate(a.work,a.names),indent=2))
