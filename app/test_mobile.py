import os,sys,ssl,threading,unittest,uuid,time,json,hashlib,secrets,urllib.request,tempfile,contextlib,importlib.util
from pathlib import Path
from unittest.mock import patch
import mobile as m, wake_relay as relay, control
from test_video_api import server

class TestMobile(unittest.TestCase):
 def setUp(self):
  self.ident=str(uuid.uuid4())
  self.data={'wake_id':self.ident,'wake_time':100}
  self.conf={'mac':'02:00:00:00:00:01','secret':'test','broadcast':'192.168.10.255'}
 def test_packet_and_receipt(self):
  captured=[]
  receipt=relay.issue(self.conf,self.data,101,lambda a,b:captured.append(b))
  self.assertEqual(len(captured[0]),102);self.assertEqual(captured[0][:6],b'\xff'*6)
  self.data['relay_receipt']=receipt
  self.assertTrue(m.wake_proof(self.data,self.conf,127,110,b'test'))
  for now,boot,secret in [(150,75,b'test'),(380,110,b'test'),(188,110,b'bad')]:
   self.assertFalse(m.wake_proof(self.data,self.conf,now,boot,secret))
  self.data['wake_time']=104
  self.assertFalse(m.wake_proof(self.data,self.conf,120,110,b'test'))
 def test_stale(self):
  with self.assertRaises(ValueError):relay.issue(self.conf,self.data,501,lambda *_:None)
 def test_manual_boot(self):
  idle=m.Idle()
  self.assertFalse(idle.arm(False,False,1))
  self.assertFalse(idle.evaluate(9000,False,False))
  self.assertFalse(m.wake_proof({},self.conf,120,110,b'test'))
 def test_timer(self):
  idle=m.Idle();self.assertTrue(idle.arm(True,False,10))
  self.assertFalse(idle.evaluate(1209,False,False))
  self.assertFalse(idle.evaluate(1210,False,True))
  self.assertFalse(idle.evaluate(2409,False,False))
  self.assertTrue(idle.evaluate(2410,False,False))
  self.assertFalse(idle.evaluate(4410,False,False))
 def test_interactive_login_cancels(self):
  idle=m.Idle();idle.arm(True,False,10)
  self.assertFalse(idle.evaluate(1210,True,False))
  self.assertFalse(idle.arm(True,False,1220))
  self.assertFalse(idle.evaluate(4000,False,False))
 def test_firmware(self):
  spec=importlib.util.spec_from_file_location('marker',Path(__file__).with_name('wake-proof.py'));module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  self.assertTrue(module.is_lan(bytes([1,25])+bytes(22)+bytes([5])))
  self.assertFalse(module.is_lan(bytes([1,25])+bytes(22)+bytes([6])))
  self.assertFalse(module.is_lan(b''))
 def test_privilege_gates(self):
  with self.assertRaises(ValueError):server.api(None,'desktop',{'mode':'full','_desktop':False})
  with self.assertRaises(ValueError):server.api(None,'desktop',{'defaultMode':'full','_desktop':False})
 def test_terminal_missing_confirmation(self):
  with tempfile.TemporaryDirectory() as td,patch('builtins.print'),patch.object(control.subprocess,'run') as run:
   script=Path(td)/'request.sh';script.write_text('id -u')
   control.terminal_review(script)
   run.assert_not_called()
   self.assertFalse((script.parent/'result').exists())
 def test_terminal_confirm_one_command(self):
  with tempfile.TemporaryDirectory() as td,patch('builtins.print'),patch.object(control.subprocess,'run') as run:
   script=Path(td)/'request.sh';script.write_text('id -u')
   run.return_value.returncode=0
   control.terminal_review(script,digest=hashlib.sha256(b'id -u').hexdigest())
   run.assert_called_once()
   self.assertEqual(run.call_args.args[0],['/usr/bin/sudo','-k','--','/bin/bash','--noprofile','--norc','-s'])
   self.assertEqual(run.call_args.kwargs['input'],b'id -u')
   self.assertEqual((script.parent/'result').read_text(),'Exit 0\n')
 def test_phone_cannot_schedule(self):
  with patch('workflows.enable') as enable,patch('workflows.disable') as disable:
   for flag in [True,False]:
    with self.assertRaisesRegex(ValueError,'on the PC'):
     server.api(None,'schedule',{'enabled':flag,'id':'example','_desktop':False})
   enable.assert_not_called();disable.assert_not_called()
 def test_relay_rotation(self):
  with tempfile.TemporaryDirectory() as td,patch.object(Path,'home',return_value=Path(td)),patch.object(relay.subprocess,'run') as run:
   path=Path(td)/'test.json';conf=dict.fromkeys(('ip','pc','mac','broadcast','token','secret','cert','key'),'synthetic')
   path.write_text(json.dumps(conf));relay.install(path)
   run.reset_mock();conf['token']='replacement';path.write_text(json.dumps(conf));relay.install(path)
   self.assertEqual([x.args[0][2] for x in run.call_args_list],['stop','daemon-reload','enable','restart'])
   config=Path(td)/'.local/share/local-ai-wake/relay.json'
   self.assertEqual(config.stat().st_mode&0o077,0)
   self.assertEqual(json.loads(config.read_bytes())['token'],'replacement')
 def test_private_https(self):
  import requests
  with tempfile.TemporaryDirectory() as td:
   folder=Path(td)
   self.enterContext(patch.object(server.chat,'DB',folder/'isolated.sqlite'))
   self.enterContext(patch.object(server,'status',return_value={'name':'test'}))
   self.enterContext(patch.object(server.f,'DATA',folder))
   server.chat.init()
   conf={'url':'https://127.0.0.1:0','token':secrets.token_hex(32)}
   pin=m.cert(folder,'127.0.0.1')
   handler=m.handler(server.Handler,conf,True)
   with m.SecureServer(('127.0.0.1',0),handler,folder,True) as httpd:
    addr='127.0.0.1:'+str(httpd.server_address[1]);host='https://'+addr
    handler.expected_host=addr;handler.expected_origin=host
    conf['url']=host
    # Harness uses an ephemeral TCP port and keeps all credentials in this temporary directory.
    httpd.RequestHandlerClass=m.handler(server.Handler,conf,True)
    threading.Thread(target=httpd.serve_forever,daemon=True).start()
    try:
     session=requests.Session();session.trust_env=False;session.verify=str(folder/'cert.pem')
     self.assertEqual(session.get(host+'/').status_code,403)
     self.assertEqual(session.post(host+'/mobile/session',json={}).status_code,403)
     resp=session.post(host+'/mobile/session',headers={'Authorization':'Bearer '+conf['token']},json={})
     self.assertTrue(resp.ok);self.assertFalse(resp.json()['auto_shutdown'])
     self.assertEqual(session.get(host+'/').status_code,200)
     self.assertEqual(session.get(host+'/pairing.json').status_code,404)
     for endpoint in ['desktop','login','schedule','rotate-phone','pairing','activate-tailnet']:
      self.assertEqual(session.post(host+'/api/'+endpoint,json={}).status_code,403)
     auth={'X-Local-AI':'desktop','Origin':host}
     self.assertTrue(session.post(host+'/api/status',json={},headers=auth).ok)
     # The Android bridge accepts underscores and rejects hyphens.
     with patch.dict(server.chat.jobs,{'synthetic':{'id':'synthetic'}}), patch('media_prompt.approve',return_value={'ok':True}) as approve:
      self.assertEqual(session.post(host+'/api/approve_media',json={'id':'synthetic'},headers=auth).json(),{'ok':True})
      self.assertFalse(approve.call_args.args[1]['_desktop'])
     # Exercise the assets available to the original Android loopback proxy.
     page=session.get(host+'/').text
     self.assertNotIn('/stats.js',page)
     self.assertNotIn('/viewer.js',page)
     self.assertNotIn('/composer.js',page)
     self.assertNotIn('/stats.css',page)
     self.assertIn('profileMode',page)
     code=session.get(host+'/ui.js').text
     self.assertIn('window.ChatStats = {install}',code)
     self.assertLess(code.index('window.ImageViewer='),code.index('window.ImageViewer.open('))
     self.assertLess(code.index('window.DraftControls='),code.index('DraftControls.install()'))
     self.assertLess(code.index('window.ChatStats = {install}'),code.index('ChatStats?.install'))
     self.assertIn('#statsPanel',session.get(host+'/ui.css').text)
     with patch.object(m.IDLE,'touch') as touch, patch.object(server.stats,'snapshot',return_value={'context':16384}):
      self.assertEqual(session.post(host+'/api/stats',json={},headers=auth).json(),{'context':16384})
      touch.assert_not_called()
     # A phone cannot opt into PC microphone access by changing the JSON request.
     with patch.object(server.chat,'DB',folder/'voice.db'), patch.object(server.dictation,'microphone',autospec=True) as microphone:
      server.chat.init()
      def voice(action,**fields):
       return session.post(host+'/api/dictation',json={'_desktop':True,'action':action,**fields},headers=auth,timeout=4)
      config=voice('get').json()
      self.assertEqual(config['inputs'],[])
      self.assertEqual(config['default'],'')
      for action in ('test','start','stop','level','cancel'):
       self.assertEqual(voice(action).status_code,400)
      self.assertEqual(voice('save',input='pc-mic',language='fr',duration=60).status_code,400)
      self.assertTrue(voice('save',input='',language='fr',duration=60).ok)
      with contextlib.closing(server.chat.connect()) as db:
       self.assertEqual(server.dictation.preferences(db,True)['language'],'auto')
      with patch.object(server.f,'transcribe',return_value='Test') as transcribe:
       self.assertEqual(session.post(host+'/api/dictate',data=b'clip',headers=auth).json(),{'text':'Test'})
       transcribe.assert_called_once_with(b'clip','fr')
      self.assertEqual(microphone.mock_calls,[])
     self.assertEqual(session.post(host+'/api/state',json={},headers={'X-Local-AI':'desktop','Origin':'https://example.com'}).status_code,403)
     self.assertTrue(session.post(host+'/mobile/activity',json={}).ok)
    finally:httpd.shutdown()

class TestHeadlessGuard(unittest.TestCase):
 """No power calls, live enrollments, privileged writes or real private data."""
 def setUp(self):
  import headless_power as h
  self.h=h
  self.conf={'mac':'02:00:00:00:00:01','uid':1222,'receipt_key':secrets.token_hex(32)}
  self.claim={'wake_id':str(uuid.uuid4()),'wake_time':1000,'relay_receipt':''}
  self.claim['relay_receipt']=relay.issue({'mac':self.conf['mac'],'broadcast':'192.168.10.255',
      'secret':self.conf['receipt_key']},self.claim,1000,lambda *_:None)

 def test_enrollment_separates_signing_key(self):
  h=self.h
  profile={'uid':1222,'mac':self.conf['mac'],'relay':{'ip':'100.100.1.1','pc':'100.100.1.2',
   'token':'test','mac':self.conf['mac'],'broadcast':'192.168.10.255','cert':'placeholder',
   'key':'fixture','secret':'untrusted','command':'must not survive'}}
  config,export=h.profile(profile,1222)
  self.assertNotEqual(export['secret'],'untrusted')
  self.assertEqual(export['secret'],config['receipt_key'])
  self.assertNotIn('command',export)
  self.assertNotIn('token',config)
  with self.assertRaises(ValueError):h.profile(profile,1111)
  profile['relay']['ip']='1.1.1.1'
  with self.assertRaises(ValueError):h.profile(profile,1222)
  profile.pop('relay')
  config,export=h.profile(profile,1222)
  self.assertIsNone(export);self.assertNotIn('receipt_key',config)

 def test_boot_proof_cannot_be_forged_by_application_key(self):
  h=self.h
  self.assertTrue(h.proof(self.conf,self.claim,1050,30))
  self.assertFalse(h.proof(dict(self.conf,receipt_key='wrong'),self.claim,1050,30))
  self.assertFalse(h.proof(self.conf,dict(self.claim,command='poweroff'),1050,30))
  self.assertFalse(h.proof(self.conf,dict(self.claim,wake_time=True),1050,30))
  for now,up in [(1050,70),(1450,300),(1510,10),(1050,-50)]:
   self.assertFalse(h.proof(self.conf,self.claim,now,up))
  with patch.object(h,'firmware',return_value=True):
   self.assertTrue(h.proof(self.conf,dict(self.claim,relay_receipt=''),1050,30))
   self.assertFalse(h.proof(self.conf,dict(self.claim,relay_receipt='bad'),1050,30))
  with patch.object(h,'firmware',return_value=False):
   self.assertFalse(h.proof(self.conf,dict(self.claim,relay_receipt=''),1050,30))

 def test_firmware_is_root_owned_and_boot_specific(self):
  h=self.h
  with tempfile.TemporaryDirectory() as td:
   folder=Path(td);marker=folder/'marker';boot=folder/'boot'
   marker.write_text(self.claim['wake_id']);boot.write_text(self.claim['wake_id'])
   with patch.object(h,'MARKER',marker),patch.object(h,'BOOT_ID',boot):
    if os.getuid()!=0:self.assertFalse(h.firmware())
    with patch.object(h,'trusted',return_value=True):
     self.assertTrue(h.firmware())
     boot.write_text(str(uuid.uuid4()));self.assertFalse(h.firmware())
    marker.unlink();marker.symlink_to(boot);self.assertFalse(h.trusted(marker))

 def test_session_and_inhibitor_vetoes(self):
  h=self.h
  def session(kind):return ['s',1001,'name','seat',13,kind,'',False,0,'path']
  with patch.object(h,'_rows',side_effect=[[session('manager'),session('greeter')],[['sleep','who','why','block',1,2]]]):
   self.assertTrue(h.safe())
  for kind in ('user','user-early','background','unknown'):
   with patch.object(h,'_rows',return_value=[session(kind)]):self.assertFalse(h.safe())
  for mode in ('block','block-weak','delay','unknown'):
   with patch.object(h,'_rows',side_effect=[[],[['sleep:shutdown','who','why',mode,1,2]]]):
    self.assertFalse(h.safe())
  with patch.object(h,'_bus',return_value=b'{"type":"unexpected","data":[[]]}'):self.assertFalse(h.safe())
  with patch.object(h,'_bus',side_effect=TimeoutError()):self.assertFalse(h.safe())

 def test_peer_credentials(self):
  h=self.h;uid=os.getuid()
  with contextlib.ExitStack() as stack:
   a,b=h.socket.socketpair(h.socket.AF_UNIX,h.socket.SOCK_SEQPACKET)
   stack.callback(a.close);stack.callback(b.close)
   self.assertFalse(h.peer_authorized(a,uid+1))
   self.assertFalse(h.peer_authorized(a,uid))
   if uid>0:
    expected=f'0::/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/local-ai.service\n'
    with patch.object(h.Path,'read_text',return_value=expected):self.assertTrue(h.peer_authorized(a,uid))

 def test_heartbeat_timeout_busy_and_replay(self):
  h=self.h;clock=h.Guard(0)
  for n in range(10,1200,10):self.assertFalse(clock.pulse(b'idle',n))
  self.assertFalse(clock.pulse(b'active',1200))
  for n in range(1210,2400,10):self.assertFalse(clock.pulse(b'idle',n))
  self.assertTrue(clock.pulse(b'idle',2400))
  for data,now in [(b'idle',2430),(b'idle',2399),(b'poweroff',2401),(b'',2401)]:
   with self.assertRaises(ValueError):clock.pulse(data,now)

 def simulate(self,kind):
  h=self.h;claim=self.claim
  class FakePeer:
   def __init__(self):self.stamp=30;self.armed=False;self.challenge=None;self.ticks=0
   def settimeout(self,_):pass
   def setblocking(self,_):pass
   def sendall(self,data):
    if data==b'armed':self.armed=True
    if data.startswith(b'check:'):self.challenge=data[6:]
   def recv(self,size,flags=None):
    if flags:
     if kind=='closed-final':return b''
     raise BlockingIOError()
    if not self.armed:return json.dumps(claim).encode()
    if self.challenge is not None:
     challenge=self.challenge;self.challenge=None
     if kind=='cancel':return b'active'
     if kind=='forged':return b'idle:'+b'0'*16
     return b'idle:'+challenge
    self.ticks+=1
    if self.ticks>120 or kind=='lost':return b''
    self.stamp+=10
    return b'idle'
  peer=FakePeer()
  def safe():
   if kind=='veto' and peer.ticks>=119:return False
   return True
  with patch.object(h,'peer_authorized',return_value=kind!='wrongpeer'),patch.object(h,'safe',side_effect=safe),\
       patch.object(h,'uptime',side_effect=lambda:peer.stamp),patch.object(h.time,'time',return_value=1050),\
       patch.object(h,'poweroff') as power,patch.object(h,'_bus',side_effect=AssertionError('No real system requests')):
   h.supervise(peer,self.conf)
   return power.call_count,peer.ticks

 def test_verified_idle_only(self):
  self.assertEqual(self.simulate('verified'),(1,120))
  for kind in ('wrongpeer','lost','closed-final','cancel','forged','veto'):
   with self.subTest(kind=kind):self.assertEqual(self.simulate(kind)[0],0)

 def test_login1_action_respects_weak_inhibitors(self):
  h=self.h
  with patch.object(h,'_bus') as mock_bus:
   h.poweroff()
   mock_bus.assert_called_once_with('call',*h.LOGIN,'PowerOffWithFlags','t','1')

 def test_app_fail_closed_and_final_touch(self):
  from unittest.mock import Mock
  h=self.h;idle=m.Idle()
  with patch.object(m.time,'time',return_value=1050),patch.object(m.time,'clock_gettime',return_value=30),\
       patch.object(m.socket,'socket',side_effect=OSError('unavailable')):
   self.assertFalse(idle.claim(self.claim,False))
  self.assertTrue(idle.blocked)
  idle=m.Idle();channel=Mock();channel.recv.side_effect=[b'check:'+bytes(16),b'ok']
  idle.channel=channel;idle.armed=True;idle.last=1;idle.reported=1
  with tempfile.TemporaryDirectory() as td,patch.object(m,'PATH',Path(td)),patch.object(m,'ACTIVE',True),\
       patch.object(m,'desktop_users',return_value=False),patch.object(m,'busy',side_effect=[False,True]),\
       patch.object(m.time,'monotonic',return_value=2000):
   idle.heartbeat()
   sent=[c.args[0] for c in channel.sendall.call_args_list]
   self.assertEqual(sent,[b'idle',b'active'])
   with patch.object(m,'ACTIVE',False):idle.heartbeat()
   self.assertFalse(idle.armed);channel.close.assert_called_once()


class TestMobileRevocation(unittest.TestCase):
 def test_live_rotation_and_revocation(self):
  import requests
  from unittest.mock import Mock
  with tempfile.TemporaryDirectory() as td,contextlib.ExitStack() as stack:
   folder=Path(td)
   stack.enter_context(patch.object(m,'PATH',folder))
   idle=m.Idle()
   stack.enter_context(patch.object(m,'IDLE',idle))
   stack.enter_context(patch.object(m,'SESSIONS',{}))
   m.cert(folder,'127.0.0.1')
   conf={'url':'https://127.0.0.1:0','token':secrets.token_hex(32)}
   httpd=stack.enter_context(m.SecureServer(('127.0.0.1',0),m.handler(server.Handler,conf,True,folder),folder,True))
   host='https://127.0.0.1:'+str(httpd.server_address[1])
   conf['url']=host
   m.save(folder/'pairing.json',conf)
   httpd.RequestHandlerClass=m.handler(server.Handler,conf,True,folder)
   threading.Thread(target=httpd.serve_forever,daemon=True).start()
   stack.callback(httpd.shutdown)
   session=stack.enter_context(requests.Session());session.trust_env=False;session.verify=str(folder/'cert.pem')
   def auth(profile):
    return session.post(host+'/mobile/session',headers={'Authorization':'Bearer '+profile['token']},json={},timeout=5).status_code
   def activity():
    return session.post(host+'/mobile/activity',json={},timeout=5).status_code
   self.assertEqual(auth(conf),200);self.assertEqual(activity(),200)
   old_cookie=session.cookies.get('localai_mobile')
   idle.armed=True;channel=idle.channel=Mock()
   new=dict(conf,token=secrets.token_hex(32))
   m.save(folder/'pairing.json',new)
   channel.close.assert_called_once();self.assertFalse(idle.armed);self.assertEqual(m.SESSIONS,{})
   self.assertEqual(activity(),403);self.assertEqual(auth(conf),403);self.assertEqual(auth(new),403)
   # Simulate the original listener's asynchronous replacement, without waiting.
   httpd.RequestHandlerClass=m.handler(server.Handler,new,True,folder)
   self.assertEqual(auth(conf),403);self.assertEqual(auth(new),200);self.assertEqual(activity(),200)
   self.assertNotEqual(session.cookies.get('localai_mobile'),old_cookie)
   # A change in another process must take effect even if in-memory sessions remain.
   token_snapshot=(folder/'pairing.json').read_bytes()
   (folder/'pairing.json').write_bytes(b'{')
   self.assertEqual(activity(),403);self.assertEqual(auth(new),403)
   (folder/'pairing.json').write_bytes(token_snapshot)
   idle.armed=True;channel=idle.channel=Mock()
   m.save(folder/'disabled',b'1')
   channel.close.assert_called_once();self.assertFalse(idle.armed);self.assertEqual(m.SESSIONS,{})
   self.assertEqual(activity(),403);self.assertEqual(auth(new),403)
   self.assertEqual(session.get(host+'/',timeout=5).status_code,403)

if __name__=='__main__':unittest.main()
