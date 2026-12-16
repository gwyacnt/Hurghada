#!/usr/bin/python3
"""A narrowly scoped Wake-on-LAN relay for a second always-on Linux device."""
import hashlib,hmac,http.server,ipaddress,json,os,secrets,socket,ssl,subprocess,sys,tempfile,time,uuid
from pathlib import Path
from urllib.parse import urlparse
NET=ipaddress.ip_network('100.64.0.0/10')
PORT=18768

def packet(mac):
    b=bytes.fromhex(mac.replace(':',''))
    if len(b)!=6:raise ValueError('Invalid MAC')
    return b'\xff'*6+b*16

def issue(config,payload,now,send):
    wake_id=str(uuid.UUID(str(payload['wake_id'])))
    timestamp=int(payload['wake_time'])
    if abs(now-timestamp)>60:raise ValueError('Stale request')
    mac=config['mac'].lower()
    raw=packet(mac)
    send(config['broadcast'],raw)
    msg=f'{wake_id}|{timestamp}|{mac}'.encode()
    return hmac.new(config['secret'].encode(),msg,hashlib.sha256).hexdigest()

def send_wol(destination,data):
    if not ipaddress.ip_address(destination).is_private:raise ValueError('Use the private LAN broadcast address')
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_BROADCAST,1)
        for _ in range(3):sock.sendto(data,(destination,9));time.sleep(.12)

def prepare(ip):
    # This branch runs on the PC. Only a separate wake key, never the chat token, reaches the relay.
    import mobile as m
    if ipaddress.ip_address(ip) not in NET:raise ValueError('Enter the Tailscale IPv4 address of the always-on relay.')
    conf=m.init()
    if ip==urlparse(conf['url']).hostname:raise ValueError('The relay must be a different machine.')
    token=secrets.token_urlsafe(36)
    folder=m.PATH/'relay';folder.mkdir(exist_ok=True,mode=0o700)
    pin=m.cert(folder,ip)
    m.save(m.PATH/'wake.key',secrets.token_hex(32).encode())
    data={'ip':ip,'pc':urlparse(conf['url']).hostname,'token':token,'mac':conf['mac'],'broadcast':conf['broadcast'],
          'secret':(m.PATH/'wake.key').read_text().strip(),'cert':(folder/'cert.pem').read_text(),'key':(folder/'key.pem').read_text()}
    m.save(folder/'relay.json',data)
    conf.update(relay_url=f'https://{ip}:{PORT}',relay_token=token,relay_cert_sha256=pin)
    m.save(m.PATH/'pairing.json',conf)
    print('Copy the private relay.json to the relay, then pair your phone again.')

def serve(config):
    if ipaddress.ip_address(config['ip']) not in NET or ipaddress.ip_address(config['pc']) not in NET:raise ValueError('Relay requires Tailscale IPs.')
    class Relay(http.server.BaseHTTPRequestHandler):
        last=0
        def log_message(self,*a):pass
        def do_POST(self):
            if (self.path!='/wake' or ipaddress.ip_address(self.client_address[0]) not in NET or
                not secrets.compare_digest(self.headers.get('Authorization',''),'Bearer '+config['token'])):
                self.send_error(403);return
            if time.monotonic()-Relay.last<10:self.send_error(429);return
            try:
                n=int(self.headers['Content-Length'])
                if not 1<=n<=2048:raise ValueError()
                payload=json.loads(self.rfile.read(n))
                try:
                    with socket.create_connection((config['pc'],18767),timeout=2):
                        self.send_error(409,'PC online');return
                except OSError:pass
                receipt=issue(config,payload,time.time(),send_wol)
                Relay.last=time.monotonic()
                body=json.dumps({'receipt':receipt}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
            except Exception:self.send_error(400)
    class Listener(http.server.HTTPServer):
        def get_request(self):
            c,client=super().get_request();c.settimeout(8)
            try:return ctx.wrap_socket(c,server_side=True),client
            except Exception:c.close();raise
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td)
        for name in ['cert','key']:(folder/name).write_text(config[name])
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(folder/'cert',folder/'key')
        Listener((config['ip'],PORT),Relay).serve_forever()

def install(path):
    home=Path.home();dest=home/'.local/share/local-ai-wake'
    dest.mkdir(mode=0o700,parents=True,exist_ok=True)
    source=Path(__file__).resolve()
    if dest.is_symlink() or dest.stat().st_uid!=os.getuid() or dest.stat().st_mode&0o077:
        raise ValueError('Use a private relay directory owned by this account.')
    unit=home/'.config/systemd/user/local-ai-wake.service';unit.parent.mkdir(parents=True,exist_ok=True)
    data=path.read_bytes()
    conf=json.loads(data)
    if not all(conf.get(k) for k in ('ip','pc','mac','broadcast','token','secret','cert','key')):
        raise ValueError('Incomplete relay profile.')
    if unit.is_symlink() or (unit.exists() and 'ExecStart=/usr/bin/python3 -I wake_relay.py serve relay.json' not in unit.read_text().splitlines()):
        raise ValueError('Existing service does not belong to this relay.')
    if unit.exists():subprocess.run(['systemctl','--user','stop',unit.name],check=True)
    for filename,content in [('wake_relay.py',source.read_bytes()),('relay.json',data)]:
        with tempfile.NamedTemporaryFile(dir=dest,delete=False) as out:out.write(content)
        Path(out.name).replace(dest/filename)
    unit.write_text('[Unit]\nDescription=Private phone wake relay\nStartLimitIntervalSec=0\n[Service]\nWorkingDirectory=%h/.local/share/local-ai-wake\nExecStart=/usr/bin/python3 -I wake_relay.py serve relay.json\nRestart=on-failure\nRestartSec=20\nUMask=0077\nNoNewPrivileges=yes\n[Install]\nWantedBy=default.target\n')
    subprocess.run(['systemctl','--user','daemon-reload'],check=True)
    subprocess.run(['systemctl','--user','enable',unit.name],check=True)
    subprocess.run(['systemctl','--user','restart',unit.name],check=True)
if __name__=='__main__':
    os.umask(0o077)
    if len(sys.argv)!=3:raise SystemExit('Use prepare RELAY_IP on the PC, or install relay.json on the relay.')
    task,value=sys.argv[1:]
    if task=='prepare':prepare(value)
    elif task=='install':install(Path(value))
    elif task=='serve':serve(json.loads(Path(value).read_bytes()))
    else:raise SystemExit(2)
