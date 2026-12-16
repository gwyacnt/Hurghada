#!/usr/bin/python3
"""Root-only, opt-in guard for one phone-woken boot. Run with python3 -I -S -B.

Only the fixed system service invokes serve(). No app imports, subprocess input,
user-supplied paths, arbitrary commands, interactive authorizations, or fallback
power actions. On malformed evidence, a local login, inhibitors, missed app
heartbeats or any unexpected error the process terminates without powering off.
"""
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import struct
import subprocess
import sys
import time
import uuid

CONFIG = Path("/etc/local-ai-power")
RUNTIME = Path("/run/local-ai-power")
MARKER = Path("/run/local-ai-wake/boot-id")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
IDLE_SECONDS = 1200
MAX_GAP = 28
BOOT_WINDOW = 240
LOGIN = ("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager")
BUS = ("/usr/bin/busctl", "--system", "--no-pager", "--timeout=3s", "--json=short")
TAILNET = ipaddress.ip_network("100.64.0.0/10")


def trusted(path, directory=False, private=False):
    st = path.lstat()
    correct_kind = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)
    return correct_kind and st.st_uid == 0 and not st.st_mode & (0o077 if private else 0o022)


def firmware():
    try:
        if not trusted(MARKER.parent, True) or not trusted(MARKER):
            return False
        return str(uuid.UUID(MARKER.read_text().strip())) == BOOT_ID.read_text().strip()
    except (OSError, ValueError):
        return False


def proof(config, claim, now, uptime):
    """Validate an exact relay signature or a root-owned current-boot LAN marker."""
    try:
        if set(claim) != {"wake_id", "wake_time", "relay_receipt"}:
            return False
        ident = str(uuid.UUID(claim["wake_id"]))
        stamp, receipt = claim["wake_time"], claim["relay_receipt"]
        if type(stamp) is not int or type(receipt) is not str:
            return False
        if not (0 <= uptime <= BOOT_WINDOW and 0 <= now - uptime - stamp <= 150 and now - stamp <= 270):
            return False
        if not receipt:
            return firmware()
        key = config.get("receipt_key")
        if not key or not re.fullmatch(r"[a-f0-9]{64}", receipt):
            return False
        body = f"{ident}|{stamp}|{config['mac']}".encode("ascii")
        return hmac.compare_digest(receipt, hmac.new(key.encode("ascii"), body, hashlib.sha256).hexdigest())
    except (AttributeError, KeyError, TypeError, ValueError, UnicodeError):
        return False


def _bus(*args):
    return subprocess.run([*BUS, *args], check=True, timeout=4, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={"LC_ALL": "C"}).stdout


def _rows(method, signature):
    result = json.loads(_bus("call", *LOGIN, method))
    if result.get("type") != signature or len(result["data"]) != 1 or type(result["data"][0]) is not list:
        raise ValueError("Invalid logind response")
    return result["data"][0]


def safe(check_inhibitors=True):
    try:
        # Even a remote shell, locked desktop or an unknown session class vetoes power-off.
        for row in _rows("ListSessionsEx", "a(sussussbto)"):
            if not isinstance(row,list) or len(row) != 10 or row[5] not in ("manager", "manager-early", "greeter"):
                return False
        if check_inhibitors:
            for row in _rows("ListInhibitors", "a(ssssuu)"):
                if not isinstance(row,list) or len(row) != 6 or not isinstance(row[0],str):
                    return False
                if "shutdown" in row[0].split(":"):
                    return False
        return True
    except Exception:
        return False


def peer_authorized(client, uid):
    """The socket is restricted to the enrolled user's actual systemd app cgroup."""
    try:
        pid, user, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid < 1 or uid != user or pid <= 1:
            return False
        expected = f"0::/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/local-ai.service"
        return expected in Path(f"/proc/{pid}/cgroup").read_text().splitlines()
    except (OSError, ValueError, struct.error):
        return False


class Guard:
    def __init__(self, now):
        self.last = self.seen = now

    def pulse(self, data, now):
        if data not in (b"active", b"idle") or now < self.seen or now - self.seen > MAX_GAP:
            raise ValueError("Lost application heartbeat")
        self.seen = now
        if data == b"active":
            self.last = now
        return now - self.last >= IDLE_SECONDS


def uptime():
    # CLOCK_BOOTTIME includes suspend. A sleep through a heartbeat is a veto.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def poweroff():
    # login1 bit 0 makes even weak block inhibitors apply to this privileged request.
    _bus("call", *LOGIN, "PowerOffWithFlags", "t", "1")


def supervise(client, config):
    """One peer connection per verified boot. No client command can request shutdown."""
    uid = config["uid"]
    if not peer_authorized(client,uid):
        return
    client.settimeout(4)
    claim = json.loads(client.recv(1025))
    if not isinstance(claim,dict) or not proof(config, claim, time.time(), uptime()) or not safe():
        return
    guard = Guard(uptime())
    client.sendall(b"armed")
    while True:
        client.settimeout(MAX_GAP)
        data = client.recv(32)
        if not data or not peer_authorized(client,uid) or not safe():
            return
        if not guard.pulse(data, uptime()):
            client.sendall(b"ok")
            continue
        # A fresh challenge forces a final check of chat activity on the app side.
        challenge = secrets.token_bytes(16)
        client.settimeout(8)
        client.sendall(b"check:" + challenge)
        response = client.recv(64)
        if response == b"active":
            guard.pulse(response, uptime())
            client.sendall(b"ok")
            continue
        if response != b"idle:" + challenge or not peer_authorized(client,uid) or not safe():
            return
        if not guard.pulse(b"idle", uptime()):
            return
        # Detect a disconnected peer or pending cancellation before crossing the boundary.
        client.setblocking(False)
        try:
            client.recv(1, socket.MSG_PEEK)
            return
        except BlockingIOError:
            pass
        poweroff()
        return


def serve():
    if not (trusted(CONFIG,True,True) and trusted(CONFIG/"guard.json",private=True)
            and trusted(RUNTIME,True)):
        raise ValueError("Unsafe service path")
    config = json.loads((CONFIG/"guard.json").read_bytes())
    uid = config["uid"]
    if type(uid) is not int or not 1 <= uid < 2**31 or uptime() > BOOT_WINDOW:
        return
    # RuntimeDirectoryPreserve=yes prevents restart, timeout or crash from allowing re-arming.
    with (RUNTIME/"started").open("xb") as f:
        f.write(b"one attempt per boot\n")
    sock = RUNTIME/"guard.sock"
    sock.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as listener:
        listener.bind(str(sock))
        os.chmod(sock,0o600)
        os.chown(sock,uid,-1)
        listener.listen(1)
        listener.settimeout(3)
        try:
            while uptime() <= BOOT_WINDOW and safe(check_inhibitors=False):
                try:
                    client,_ = listener.accept()
                except socket.timeout:
                    continue
                with client:
                    if not peer_authorized(client,uid):
                        continue
                    supervise(client,config)
                    return
        finally:
            sock.unlink(missing_ok=True)


def profile(data, uid):
    """Validate enrollment data without executing or opening anything from the user."""
    if type(uid) is not int or not 1 <= uid < 2**31 or data.get("uid") != uid:
        raise ValueError("Enrollment must be run by the desktop account using sudo")
    mac = data.get("mac","").lower()
    if not re.fullmatch(r"(?:[a-f0-9]{2}:){5}[a-f0-9]{2}",mac) or int(mac[:2],16)&1 or mac=="00:00:00:00:00:00":
        raise ValueError("Invalid Ethernet address")
    config={"uid":uid,"mac":mac}
    relay=data.get("relay")
    if relay is None:
        return config,None
    if not isinstance(relay,dict) or relay.get("mac","").lower()!=mac:
        raise ValueError("The relay must wake this PC")
    for field in ("ip","pc"):
        if ipaddress.ip_address(relay[field]) not in TAILNET:
            raise ValueError("The relay must be on the tailnet")
    if relay["ip"]==relay["pc"] or not ipaddress.ip_address(relay["broadcast"]).is_private:
        raise ValueError("Check the relay network settings")
    export={k:relay[k] for k in ("ip","pc","token","mac","broadcast","cert","key")}
    if not all(isinstance(s,str) and 0<len(s)<16384 for s in export.values()):
        raise ValueError("Invalid relay profile")
    # The desktop app does not receive this signing key. Copy the protected export directly
    # to the always-on relay through an administrator-controlled channel.
    config["receipt_key"]=export["secret"]=secrets.token_hex(32)
    return config,export


def _write(name,data):
    temp=CONFIG/("."+secrets.token_hex(12))
    with temp.open("xb") as f:
        f.write(json.dumps(data).encode("utf-8"))
    temp.replace(CONFIG/name)


def enroll():
    uid=int(os.environ["SUDO_UID"])
    raw=sys.stdin.buffer.read(65537)
    if len(raw)>65536:
        raise ValueError("Invalid configuration")
    config,relay=profile(json.loads(raw),uid)
    CONFIG.mkdir(mode=0o700,exist_ok=True)
    if not trusted(CONFIG,True,True):
        raise ValueError("Unsafe configuration directory")
    if (CONFIG/"guard.json").exists():
        old=json.loads((CONFIG/"guard.json").read_bytes())
        if old.get("uid") != uid:
            raise ValueError("A different account already enrolled the service")
    if relay is not None:
        _write("relay.json",relay)
    else:
        (CONFIG/"relay.json").unlink(missing_ok=True)
    _write("guard.json",config)
    if relay is not None:
        print("Relay signing key refreshed. Transfer the protected /etc/local-ai-power/relay.json directly to the relay.")
        print("Use this file in place of the earlier relay profile. Keep the new key off the desktop account.")


if __name__=="__main__":
    os.umask(0o077)
    if os.geteuid()!=0 or not sys.flags.isolated or not sys.flags.no_site:
        raise SystemExit("Run only as an isolated, installed system service.")
    try:
        if sys.argv[1:]==["--enroll"]:
            enroll()
        elif not sys.argv[1:]:
            serve()
        else:
            raise ValueError("Invalid option")
    except Exception:
        raise SystemExit("Guard stopped without authorizing a power action. Check configuration and boot evidence.") from None
