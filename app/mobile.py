"""Tailnet-only, pinned HTTPS transport and conservative phone-wake ownership checks."""
from pathlib import Path
import base64, datetime, hashlib, hmac, http.cookies, http.server, ipaddress, json, os, re, secrets, socket, ssl, subprocess, threading, time, uuid, struct, sys
from urllib.parse import urlparse
import features as f
import chat
PATH=f.DATA/'phone'
PORT=18767
NETWORK=ipaddress.ip_network('100.64.0.0/10')
ACTIVE=False
MESSAGE='Phone access has not been configured.'
SESSIONS={}
LOCK=threading.Lock()
GUARD_SOCKET='/run/local-ai-power/guard.sock'

def save(path,data):
    if isinstance(data,dict):data=json.dumps(data,indent=2).encode()
    temp=path.with_name('.'+path.name+'-'+secrets.token_hex(4))
    with temp.open('xb') as out:out.write(data)
    temp.chmod(0o600)
    if path in (PATH/'pairing.json',PATH/'disabled'):
        # Serialize the authoritative on-disk change with session validation,
        # independent of the listener's periodic network and certificate refresh.
        with LOCK:
            replacing=path.exists() or path.name=='disabled'
            temp.replace(path)
            SESSIONS.clear()
            if replacing:IDLE.stop()
    else:
        temp.replace(path)

def current_pairing(conf,folder):
    try:
        # Atomic replacement means readers see the entire old or new profile.
        # Missing, malformed, disabled or different profiles fail closed.
        return (not (folder/'disabled').exists() and
                json.loads((folder/'pairing.json').read_bytes())==conf and
                not (folder/'disabled').exists())
    except (OSError,ValueError,TypeError):
        return False

def cmd(argv):
    return subprocess.check_output(argv,timeout=8,stderr=subprocess.DEVNULL,text=True).strip()

def cert(folder,address):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Local AI private service')])
    now=datetime.datetime.now(datetime.timezone.utc)
    crt=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now-datetime.timedelta(minutes=5)).not_valid_after(now+datetime.timedelta(days=730))
         .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]),critical=False)
         .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
         .sign(key,hashes.SHA256()))
    save(folder/'cert.pem',crt.public_bytes(serialization.Encoding.PEM))
    save(folder/'key.pem',key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    return crt.fingerprint(hashes.SHA256()).hex()

def nic():
    devices=json.loads(cmd(['ip','-j','-4','addr','show','up']))
    options=[]
    for d in devices:
        if not (Path('/sys/class/net')/d['ifname']/'device').exists():continue
        d['address']=(Path('/sys/class/net')/d['ifname']/'address').read_text().strip()
        for ip in d['addr_info']:
            if ip['family']=='inet' and ip.get('broadcast') and re.fullmatch(r'[0-9a-f:]{17}',d.get('address','')):
                options.append((int(d['ifname'].startswith('en')),d['address'],ip['broadcast']))
    if not options:raise ValueError('No active Ethernet device was found.')
    return max(options)[1:]

def init(rotate=False):
    PATH.mkdir(mode=0o700,parents=True,exist_ok=True)
    file=PATH/'pairing.json'
    if file.exists() and not rotate:return json.loads(file.read_bytes())
    address=cmd(['tailscale','ip','-4']).splitlines()[0]
    if ipaddress.ip_address(address) not in NETWORK:raise ValueError('Tailscale has no private IPv4 address.')
    mac,broadcast=nic()
    conf={'url':'https://'+address+':'+str(PORT),'token':secrets.token_urlsafe(36),'mac':mac,'broadcast':broadcast,'cert_sha256':cert(PATH,address)}
    if not (PATH/'wake.key').exists():save(PATH/'wake.key',secrets.token_hex(32).encode())
    save(file,conf)
    return conf

def desktop_users():
    try:
        sessions=json.loads(cmd(['loginctl','list-sessions','--json=short']))
        return any(s.get('class') not in ('manager','manager-early','greeter','background','background-light') for s in sessions)
    except Exception:return True

def busy():
    if chat.lock.locked():return True
    try:
        # Never cut short a scheduled workflow, a system maintenance task, or a power inhibitor.
        running=cmd(['systemctl','--user','list-units','--state=running,activating','--no-legend','local-ai-workflow-*.service','local-ai-bench-*.service','local-ai-*fetch*.service'])
        if running:return True
        inhibitors=json.loads(cmd(['busctl','--json=short','call','org.freedesktop.login1','/org/freedesktop/login1','org.freedesktop.login1.Manager','ListInhibitors']))['data'][0]
        return any('shutdown' in x[0] and x[3] in ('block','block-weak') for x in inhibitors)
    except Exception:return True

def booted():
    return time.time()-time.clock_gettime(time.CLOCK_BOOTTIME)

def wake_proof(data,conf,now,boot,secret):
    # A mere app connection, stale token or already-running PC never qualifies.
    try:
        ident=str(uuid.UUID(str(data['wake_id'])))
        stamp=int(data['wake_time'])
        if not (0<=now-boot<=240 and 0<=boot-stamp<=150 and now-stamp<=270):return False
        receipt=data.get('relay_receipt','')
        body=f"{ident}|{stamp}|{conf['mac'].lower()}".encode()
        digest=hmac.new(secret,body,hashlib.sha256).hexdigest()
        if receipt and secrets.compare_digest(receipt,digest):return True
        # Direct Wi-Fi wake must also be confirmed as a LAN boot by the firmware.
        evidence=Path('/run/local-ai-wake/boot-id')
        if not receipt and evidence.is_file() and evidence.stat().st_uid==0 and not evidence.stat().st_mode & 0o022:
            return evidence.read_text().strip()==Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except Exception:pass
    return False

class Idle:
    def __init__(self):
        self.armed=False;self.last=0;self.blocked=False;self.guard=threading.Lock()
        self.channel=None;self.reported=None;self.pending=threading.Event();self.owner=None
    def arm(self,proof,local,now):
        with self.guard:
            if local:self.blocked=True;self.armed=False
            if proof and not self.blocked:self.armed=True;self.last=now
            return self.armed
    def touch(self):
        self.pending.set()
        with self.guard:self.last=time.monotonic()
    def evaluate(self,now,local,working):
        with self.guard:
            if local:self.armed=False;self.blocked=True
            if not self.armed:return False
            if working:self.last=now;return False
            if now-self.last<1200:return False
            self.armed=False;self.blocked=True
            return True

    def _stop(self):
        if self.channel is not None:
            self.channel.close()
            self.channel=None
        self.armed=False;self.blocked=True

    def stop(self):
        with self.guard:self._stop()

    def claim(self,data,local,conf=None):
        # The privileged guard is optional. There is deliberately no fallback
        # invocation of poweroff, sudo, desktop authorization or a shell.
        with self.guard:
            if local:
                self._stop()
                return False
            if self.blocked or self.armed or not data.get('wake_id'):return self.armed
            now=time.time();age=time.clock_gettime(time.CLOCK_BOOTTIME)
            try:
                stamp=data['wake_time'];ident=str(uuid.UUID(str(data['wake_id'])))
                receipt=data.get('relay_receipt','')
                if (type(stamp) is not int or type(receipt) is not str or len(receipt)>64 or
                        not (0<=age<=240 and 0<=now-age-stamp<=150 and now-stamp<=270)):return False
                claim={'wake_id':ident,'wake_time':stamp,'relay_receipt':receipt}
                self.channel=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
                self.channel.settimeout(9)
                self.channel.connect(GUARD_SOCKET)
                _,uid,_=struct.unpack('3i',self.channel.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
                if uid!=0:raise ValueError('Untrusted power guard')
                self.channel.sendall(json.dumps(claim).encode())
                if self.channel.recv(64)!=b'armed':raise ValueError('Wake proof not accepted')
                self.armed=True;self.last=time.monotonic();self.reported=None
                self.owner=dict(conf) if conf is not None else None
            except (OSError,ValueError,TypeError,KeyError,struct.error):
                self._stop()
            return self.armed

    def valid(self):
        return (ACTIVE and not (PATH/'disabled').exists() and
                (self.owner is None or current_pairing(self.owner,PATH)) and not desktop_users())

    def heartbeat(self):
        # User activity and work restart the idle interval. The guard keeps
        # its own independent clock and rejects a lost or late heartbeat.
        with self.guard:
            if not self.armed or self.channel is None:return
            try:
                if not self.valid():return self._stop()
                working=busy()
                if working:self.last=time.monotonic()
                changed=working or self.reported!=self.last or self.pending.is_set()
                self.pending.clear()
                self.reported=self.last
                self.channel.sendall(b'active' if changed else b'idle')
                response=self.channel.recv(64)
                if response.startswith(b'check:') and len(response)==22:
                    if not self.valid():return self._stop()
                    if busy() or time.monotonic()-self.last<1200 or self.pending.is_set():
                        self.last=time.monotonic()
                        self.channel.sendall(b'active')
                    else:
                        self.channel.sendall(b'idle:'+response[6:])
                    response=self.channel.recv(64)
                if response!=b'ok':self._stop()
            except Exception:
                self._stop()

IDLE=Idle()
def monitor():
    while True:
        time.sleep(10)
        if IDLE.armed:IDLE.heartbeat()

def enrollment():
    # Passed through a private pipe, never a command-line argument or log.
    conf=json.loads((PATH/'pairing.json').read_bytes())
    profile={'uid':os.getuid(),'mac':conf['mac']}
    if conf.get('relay_url'):
        relay=json.loads((PATH/'relay/relay.json').read_bytes())
        if (relay.get('ip')!=urlparse(conf['relay_url']).hostname or
            relay.get('pc')!=urlparse(conf['url']).hostname or
            relay.get('token')!=conf.get('relay_token')):
            raise ValueError('Prepare the relay profile again before enrollment.')
        profile['relay']={k:relay[k] for k in ('ip','pc','token','mac','broadcast','cert','key')}
    return profile

def handler(parent,conf,testing=False,auth_folder=None):
    conf=dict(conf)
    addr=urlparse(conf['url']).netloc
    fingerprint=hashlib.sha256(json.dumps(conf,sort_keys=True).encode()).digest()
    folder=auth_folder if testing else PATH
    def current():
        return folder is None or current_pairing(conf,folder)
    class Phone(parent):
        mobile=True
        expected_host=addr
        expected_origin=conf['url']
        def authenticated(self):
            try:
                cookie=http.cookies.SimpleCookie(self.headers.get('Cookie','')).get('localai_mobile')
                if not cookie:return False
                with LOCK:
                    item=SESSIONS.get(cookie.value)
                    return bool(item and time.monotonic()<item[0] and item[1]==self.client_address[0]
                                and hmac.compare_digest(item[2],fingerprint) and current())
            except Exception:return False
        def do_GET(self):
            if not self.authenticated():return self.denied()
            return super().do_GET()
        def do_POST(self):
            if self.headers.get('Host')!=addr:return self.denied()
            self.connection.settimeout(30)
            path=urlparse(self.path).path
            if path=='/mobile/session':
                with LOCK:allowed=current()
                if not allowed or not hmac.compare_digest(self.headers.get('Authorization','').encode(),
                                                           ('Bearer '+conf['token']).encode()):return self.denied()
                try:
                    n=int(self.headers.get('Content-Length',0))
                    if not 0<=n<=4096:raise ValueError()
                    data=json.loads(self.rfile.read(n) or b'{}')
                    if not isinstance(data,dict):raise ValueError()
                except Exception:return self.denied()
                value=secrets.token_urlsafe(40)
                with LOCK:
                    # Check again after reading the body. Revocation may have
                    # happened while a slow client was sending its request.
                    if not current():return self.denied()
                    for k,v in list(SESSIONS.items()):
                        if v[0]<=time.monotonic():SESSIONS.pop(k,None)
                    if len(SESSIONS)>=64:SESSIONS.pop(next(iter(SESSIONS)))
                    SESSIONS[value]=(time.monotonic()+86400,self.client_address[0],fingerprint)
                if not testing:
                    IDLE.claim(data,desktop_users(),conf)
                    if not chat.lock.locked() and not f.service('is-active'):f.service('start')
                with LOCK:allowed=value in SESSIONS and current()
                if not allowed:return self.denied()
                IDLE.touch()
                return self.send({'auto_shutdown':IDLE.armed,'expires_in':86400},headers={'Set-Cookie':'localai_mobile='+value+'; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=86400'})
            if not self.authenticated():return self.denied()
            if path=='/mobile/activity':
                IDLE.touch()
                return self.send({'auto_shutdown':IDLE.armed})
            if path in ('/api/login','/api/desktop','/api/pairing','/api/activate-tailnet','/api/schedule','/api/rotate-phone','/api/revoke-phone'):return self.denied()
            if path not in ('/api/status','/api/job','/api/state','/api/models','/api/stats','/api/sidebar'):IDLE.touch()
            return super().do_POST()
    return Phone

class SecureServer(http.server.ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,bind,cls,folder,local_test=False):
        self.local_test=local_test
        self.ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        self.ctx.load_cert_chain(folder/'cert.pem',folder/'key.pem')
        super().__init__(bind,cls)
    def verify_request(self,request,address):
        ip=ipaddress.ip_address(address[0])
        return ip.is_loopback if self.local_test else ip in NETWORK
    def process_request_thread(self,request,client_address):
        try:
            request.settimeout(12)
            sock=self.ctx.wrap_socket(request,server_side=True)
        except (OSError,ssl.SSLError):
            request.close();return
        super().process_request_thread(sock,client_address)

def tail_ready(address):
    try:
        entries=json.loads(cmd(['ip','-j','-4','addr','show','dev','tailscale0']))
        return bool(entries and any(i.get('local')==address for i in entries[0]['addr_info']))
    except Exception:return False

def run(parent):
    global ACTIVE,MESSAGE
    threading.Thread(target=monitor,daemon=True).start()
    while True:
        if not (PATH/'pairing.json').exists() or (PATH/'disabled').exists():
            time.sleep(15);continue
        try:
            conf=json.loads((PATH/'pairing.json').read_bytes());url=urlparse(conf['url'])
            if ipaddress.ip_address(url.hostname) not in NETWORK:raise ValueError('Invalid tailnet address')
            if not tail_ready(url.hostname):
                MESSAGE='Tailscale is disconnected. Reconnect on this PC to use the phone.'
                time.sleep(20);continue
            with SecureServer((url.hostname,PORT),handler(parent,conf),PATH) as srv:
                ACTIVE=True;MESSAGE='Private HTTPS gateway ready on Tailscale.'
                srv.timeout=3
                check=time.monotonic()+18
                while not (PATH/'disabled').exists():
                    srv.handle_request()
                    if time.monotonic()>=check:
                        if not tail_ready(url.hostname) or json.loads((PATH/'pairing.json').read_bytes())!=conf:break
                        check=time.monotonic()+18
        except Exception as e:
            MESSAGE='The phone gateway is unavailable. Check Tailscale and the pairing file.'
        finally:
            ACTIVE=False
            if IDLE.armed:IDLE.stop()
        time.sleep(3)

def enable_tailnet(power_only=False):
    app=f.ROOT/'phone-access.sh'
    subprocess.Popen(['/usr/bin/gnome-terminal','--title=Local AI · Phone access','--','/bin/bash',str(app)]+(['--headless'] if power_only else []),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def details():
    return {'ready':ACTIVE,'message':MESSAGE,'paired':(PATH/'pairing.json').is_file(),'armed':IDLE.armed,'guard':Path('/etc/systemd/system/local-ai-headless-power.service').is_file(),'disabled':(PATH/'disabled').exists()}
if __name__=='__main__':
    os.umask(0o077)
    if sys.argv[1:]==['--headless-profile']:
        if sys.stdout.isatty():raise SystemExit('Use the private enrollment pipeline.')
        print(json.dumps(enrollment()))
    elif not sys.argv[1:]:
        init()
        print('Private device pairing file prepared.')
    else:raise SystemExit('Unknown setup option.')
