"""Exercise an installed desktop using one disposable, synthetic conversation."""
import os,sys,subprocess,requests,io,zipfile,secrets,time,json,contextlib,urllib.request
from pathlib import Path
BASE=Path(__file__).resolve().parent
from desktop import proof,verified_backend,NoRedirect
import importer,features as f
URL='http://127.0.0.1:18765'
HEADERS={'X-Local-AI':'desktop','Origin':URL}
def session():
 global s
 s=requests.Session()
 s.trust_env=False
 for _ in range(90):
  try:
   if s.get(URL+'/ready',timeout=1).ok:break
  except requests.RequestException:pass
  time.sleep(1)
 assert verified_backend(urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()))
 secret=proof()
 assert s.post(URL+'/api/state',headers=HEADERS,json={}).status_code==403
 assert s.post(URL+'/api/login',headers=HEADERS,json={'proof':secret}).ok
 assert s.post(URL+'/api/login',headers=HEADERS,json={'proof':secret}).status_code==403
 assert s.post(URL+'/api/state',headers={**HEADERS,'Origin':'https://example.com'},json={}).status_code==403
 assert s.post(URL+'/api/state',headers={**HEADERS,'Host':'example.com'},json={}).status_code==403
 assert s.get(URL+'/file?id=missing').status_code==404
 print('Access control and login checks passed',flush=True)
def api(cmd,d=None,data=None,name=''):
 r=s.post(URL+'/api/'+cmd,headers={**HEADERS,'X-Name':name},json=d or {} if data is None else None,data=data,timeout=140)
 if not r.ok:raise RuntimeError((cmd,r.status_code,r.text[:130]))
 if cmd=='speech':return r.content
 return r.json()
def wait_model():
 for _ in range(220):
  st=api('status')
  if st['ready']:return st
  time.sleep(1)
 raise TimeoutError('No model')
def gen(cid,text,**options):
 ticket=api('send',dict(id=cid,text=text,max_tokens=1024,**options))
 t=time.monotonic()
 while time.monotonic()-t<700:
  j=api('job',{'id':ticket['job']})
  if j['done']:
   if j.get('error'):raise RuntimeError(j['error'])
   print('Synthetic turn completed',j['trace']['seconds'],'s',flush=True)
   return j
  time.sleep(.4)
 raise TimeoutError('Generation timeout')
def cleanup(cid):
 with contextlib.closing(importer.connect()) as c,c:
  r=c.execute("SELECT title FROM chats WHERE id=? AND source='chatgpt'",(cid,)).fetchone()
  if not r or r[0]!='Desktop integration fixture '+cid:return
  files=[Path(x[0]) for x in c.execute("SELECT path FROM attachments WHERE chat_id=? AND source='local'",(cid,))]
  c.execute('DELETE FROM chats WHERE id=?',(cid,))
  for p in files:
   if p.parent in [f.GENERATED,f.DATA/'uploads'] and not c.execute('SELECT 1 FROM attachments WHERE path=?',(str(p),)).fetchone():p.unlink(missing_ok=True)
def exercise(restart=True,picture=False):
 session()
 st=wait_model()
 print('Engine:',st['name'],flush=True)
 s0=api('state')['stats']

 cid='fixture-'+secrets.token_hex(8)
 conversation={'id':cid,'title':'Desktop integration fixture '+cid,'current_node':'second','mapping':{
  'first':{'parent':None,'message':{'author':{'role':'user'},'content':{'parts':['Remember the exact project code TULIP-472.']},'create_time':1699500000}},
  'second':{'parent':'first','message':{'author':{'role':'assistant'},'content':{'parts':['I will remember TULIP-472.']},'create_time':1699500010}}}}
 z=io.BytesIO()
 with zipfile.ZipFile(z,'w') as archive:
  archive.writestr('folder/conversations-001.json',json.dumps([conversation]))
  archive.writestr('folder/conversations-002.json','[]')
 try:
  assert api('import',data=z.getvalue(),name='fixture.zip')['imported']==1
  assert any(r['id']==cid for r in api('list',{'q':'TULIP-472'})['chats'])
  assert len(api('detail',{'id':cid})['messages'])==2
  if restart:
   subprocess.run(['systemctl','--user','restart','local-ai.service'],check=True)
   session()
   wait_model()
  a=gen(cid,'Return only the exact project code I asked you to remember.')
  assert 'TULIP-472' in a['text'].upper()
  b=api('upload',data=b'archive seal: MAGENTA-619\nquantity: 337\n',name='seal.txt')
  a=gen(cid,'What is the exact archive seal in the attached file? Output the seal only.',files=[b])
  assert 'MAGENTA-619' in a['text'].upper()
  # This fixture deliberately tests the isolated worker, independent of desktop defaults.
  api('desktop',{'id':cid,'mode':'off'})
  a=gen(cid,'Call the python tool now to compute 337 multiplied by 143. Print the result, then reply with only that number.',mode='analysis',tools=True)
  assert 'python' in a['tools'] and '48191' in a['text'].replace(',','')
  assert api('import',data=z.getvalue(),name='fixture.zip')['imported']==1
  if restart:
   subprocess.run(['systemctl','--user','restart','local-ai.service'],check=True)
   session()
  info=api('detail',{'id':cid})
  assert len(info['messages'])==8 and info['messages'][-1]['id']==a['reply']
  assert info['messages'][4]['attachments'][0]['name']=='seal.txt'
  for fmt in ['pdf','docx','pptx','xlsx']:
   file=api('document',{'id':a['reply'],'format':fmt})
   r=s.get(URL+'/file',params={'id':file['id']})
   assert r.ok and ('attachment' in r.headers['Content-Disposition']) and r.content.startswith(b'%PDF' if fmt=='pdf' else b'PK')
  print('All four document types downloaded, reimport and persistence checks passed',flush=True)
  wav=api('speech',{'text':'This is a local speaker test.'})
  assert wav[:4]==b'RIFF'
  sample=BASE/'cache/whisper.cpp/samples/jfk.wav'
  if sample.is_file() and st.get('voice'):
   voice=api('dictate',data=sample.read_bytes())
   assert 'country' in voice['text'].lower()
   print('Both voice API paths passed',flush=True)
  else:print('Read-aloud passed. No bundled sample for optional transcription.')
  if picture:
   a=gen(cid,'A watercolor of a lighthouse on a rocky coast at sunrise',picture=True)
   pic=api('detail',{'id':cid})['messages'][-1]['attachments'][0]
   img=s.get(URL+'/file',params={'id':pic['id'],'image':'1'})
   assert img.ok and img.content.startswith(b'\x89PNG')
   print('Image generation passed, model returned',wait_model()['ready'],flush=True)
 finally:
  cleanup(cid)
  s1=api('state')['stats']
  with contextlib.closing(importer.connect()) as c:
   assert not c.execute('SELECT 1 FROM chats WHERE id=?',(cid,)).fetchone()
   assert not c.execute('SELECT 1 FROM attachments WHERE chat_id=?',(cid,)).fetchone()
   assert not c.execute('SELECT 1 FROM messages WHERE chat_id=?',(cid,)).fetchone()
   assert not c.execute('PRAGMA foreign_key_check').fetchall()
  print('Fixture removed; concurrent archive updates:',s0!=s1,flush=True)
  assert all(s1[key]>=s0[key] for key in ('chats','messages','attachments','library','files','codex','openwebui'))
if __name__=='__main__':
 if not __debug__:raise SystemExit('Run tests without -O.')
 if not f.online():raise SystemExit('Start Local AI and wait for the model first.')
 if not f.ROOT.samefile(BASE):raise SystemExit('Run the installed copy.')
 exercise('--restart' in sys.argv,'--picture' in sys.argv)
