#!/usr/bin/env python3
"""Exercise one already-running local endpoint with synthetic inputs only."""
from pathlib import Path
import base64, json, os, struct, sys, threading, time, urllib.request, urllib.error, zlib
os.umask(0o077)
HOME = Path(__file__).resolve().parent
pick = (HOME/'config.json').readlink().stem
assert pick in ('gyro', 'qwen4', 'llama')
cfg = json.loads((HOME/'config.json').read_text())
key = (HOME/'../data/engine.key').read_text().strip()
url = 'http://127.0.0.1:18766/v1'
sys.path.insert(0,str(HOME.parent))
from features import own_engine_port
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):return None
http = urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
def fetch(path, body=None, auth=True, timeout=180):
    if not own_engine_port():raise OSError('Model listener not ready for this account.')
    data = json.dumps(body).encode() if body is not None else None
    headers = {'Content-Type':'application/json'}
    if auth:
        headers['Authorization']='Bearer '+key
    req = urllib.request.Request(url+path,data=data,headers=headers)
    return http.open(req,timeout=timeout)
def test_image():
    def chunk(t,data):
        return struct.pack('!I',len(data))+t+data+struct.pack('!I',zlib.crc32(t+data))
    width,height=336,224
    pixels=(b'\x00'+bytes((246,12,9))*(width//2)+bytes((4,26,251))*(width//2))*height
    png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(pixels))+chunk(b'IEND',b'')
    return 'data:image/png;base64,'+base64.b64encode(png).decode()
def read_sensor(name):
    try:return int(Path('/sys/class/drm/card0/device',name).read_text().strip())
    except (ValueError,OSError):return -1
measurements={'profile':pick,'model':cfg['model'],'timestamp':time.strftime('%Y-%m-%d %H:%M:%S %z'),'requests':[]}
def save():
    (HOME/'logs'/f'{pick}-bench.json').write_text(json.dumps(measurements,indent=2,ensure_ascii=False)+'\n')
def request(name, messages, stream=False, max_tokens=60, **extra):
    body=dict(model=cfg['model'],messages=messages,temperature=0,max_tokens=max_tokens,stream=stream,**cfg['extra_body'],**extra)
    stop=threading.Event()
    usage=[]
    def record():
        while not stop.is_set():
            usage.append((read_sensor('gpu_busy_percent'),read_sensor('mem_info_vram_used')))
            stop.wait(0.1)
    thread=threading.Thread(target=record,daemon=True)
    thread.start()
    start=time.monotonic(); row={'test':name}; measurements['requests'].append(row)
    result={'role':'assistant','content':''}
    try:
        if stream:body['stream_options']={'include_usage':True}
        with fetch('/chat/completions',body) as response:
            if not stream:
                j=json.load(response)
                result=j['choices'][0]['message']
                row['usage']=j.get('usage')
                row['finish']=j['choices'][0].get('finish_reason')
            else:
                for chunk in response:
                    if not chunk.startswith(b'data:'):continue
                    data=chunk[5:].strip()
                    if data==b'[DONE]':break
                    j=json.loads(data)
                    if j.get('usage'):row['usage']=j['usage']
                    if not j.get('choices'):continue
                    choice=j['choices'][0]
                    part=choice['delta'].get('content')
                    if part:
                        if not result['content']:row['first_text_sec']=round(time.monotonic()-start,3)
                        result['content']+=part
                    if choice.get('finish_reason'):row['finish']=choice['finish_reason']
        row['content']=(result.get('content') or '')[:600]
        if result.get('tool_calls'):row['tool_calls']=result['tool_calls']
    except urllib.error.HTTPError as e:
        row['error']=str(e)+' '+e.read(400).decode(errors='replace')
    except Exception as e:
        row['error']=str(e)[:400]
    finally:
        stop.set();thread.join()
        row['seconds']=round(time.monotonic()-start,3)
        row['peak_gpu_percent']=max((x[0] for x in usage),default=-1)
        row['peak_vram_bytes']=max((x[1] for x in usage),default=-1)
        save()
        print(json.dumps(row,ensure_ascii=False),flush=True)
    return result
def user(text):
    return {'role':'user','content':text}
def main():
    deadline=time.monotonic()+240
    while True:
        try:
            with fetch('/models',timeout=4) as response:
                models=[m['id'] for m in json.load(response)['data']]
                if cfg['model'] in models:break
        except (ValueError,OSError,KeyError):
            pass
        if time.monotonic()>deadline:raise RuntimeError('The selected model did not become ready')
        time.sleep(2)
    measurements['api_ids']=models
    try:
        with fetch('/chat/completions', {}, auth=False):measurements['anonymous_status']=200
    except urllib.error.HTTPError as e:
        measurements['anonymous_status']=e.code
    save()
    assert measurements['anonymous_status'] in (401,403), 'Chat completion request did not reject anonymous access'
    messages=[user('Remember the code ORBIT-72 for the next turn. What is 13 plus 4? Reply with the number only.')]
    first=request('prompt',messages,True)
    messages.extend([first,user('What code did I ask you to remember? Reply with the code only.')])
    follow=request('follow_up',messages,True)
    msgs=[user('Call lookup_color with the key "J7". You must use the tool to find the value.')]
    tools=[{'type':'function','function':{'name':'lookup_color','description':'Look up the color for a key in a local test fixture.','parameters':{'type':'object','properties':{'key':{'type':'string'}},'required':['key']}}}]
    reply=request('tool_call',msgs,tools=tools,tool_choice='auto',max_tokens=120)
    tool_ok=False
    calls=reply.get('tool_calls') or []
    if len(calls)==1 and calls[0]['function']['name']=='lookup_color':
        item=calls[0]
        try:args=json.loads(item['function']['arguments'])
        except (ValueError,TypeError):args={}
        if args.get('key')=='J7':
            value={'J7':'saffron'}[args['key']]
            msgs.extend([{'role':'assistant','content':reply.get('content') or '','tool_calls':calls},{'role':'tool','tool_call_id':item['id'],'content':json.dumps({'color':value})}])
            end=request('tool_result',msgs,tools=tools)
            tool_ok=value in (end.get('content') or '').lower()
    answer=''
    if cfg['vision']:
        img=request('image',[user([{'type':'text','text':'Which two colors fill the left and right halves of the picture? List left first, then right. Name the colors only.'},{'type':'image_url','image_url':{'url':test_image()}}])])
        answer=(img.get('content') or '').lower()
    request('short_answer',[user('In exactly three sentences, describe how rain forms and why it falls.')],True,max_tokens=120)
    checks={'prompt':'17' in (first.get('content') or ''),'follow_up':'ORBIT-72' in (follow.get('content') or ''),'tool':tool_ok,'image':0<=answer.find('red')<answer.find('blue'),'gpu_activity':max(x['peak_gpu_percent'] for x in measurements['requests'])>15}
    measurements['checks']=checks;save()
    print(checks)
    return 0 if all(checks.values()) else 1
if __name__=='__main__':sys.exit(main())
