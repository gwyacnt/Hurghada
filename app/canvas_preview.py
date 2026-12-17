"""One private offline WebKit surface per interactive HTML preview.

Only pixels cross back to the chat. The process has its own network namespace,
temporary filesystem and Broadway display, with no user files or desktop bus.
"""
import base64
import json
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import sys
import threading
import time


def _worker():
    import gi
    gi.require_version('Gtk','3.0')
    gi.require_version('WebKit2','4.1')
    from gi.repository import GLib, Gtk, Gdk, WebKit2
    Gtk.Settings.get_default().set_property("gtk-xft-dpi",96*1024)
    Gdk.Screen.get_default().set_resolution(96)
    from io import BytesIO
    from PIL import Image
    context=WebKit2.WebContext.new_ephemeral()
    web=WebKit2.WebView.new_with_context(context)
    settings=web.get_settings()
    settings.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
    settings.set_enable_html5_local_storage(False)
    settings.set_enable_webgl(False)
    settings.set_enable_media_stream(False)
    settings.set_javascript_can_open_windows_automatically(False)
    web.connect('permission-request',lambda w,p:(p.deny(),True)[1])
    def policy(web,decision,kind):
        if kind==WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            uri=decision.get_navigation_action().get_request().get_uri()
            if uri not in (None,'about:blank','') and not uri.startswith('about:blank#'):
                decision.ignore()
                return True
        if kind==WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        return False
    web.connect('decide-policy',policy)
    web.connect('script-dialog',lambda *a:True)
    web.connect('run-file-chooser',lambda w,p:(p.cancel(),True)[1])
    context.connect('download-started',lambda ctx,d:d.cancel())
    win=Gtk.OffscreenWindow()
    win.set_default_size(900,600)
    win.add(web)
    win.show_all()
    last=None
    def frame():
        nonlocal last
        pixels=win.get_pixbuf()
        img=Image.frombytes('RGBA',(900,600),pixels.get_pixels()).convert('RGB')
        encoded=BytesIO()
        img.save(encoded,format='JPEG',quality=86)
        blob=encoded.getvalue()
        print(base64.b64encode(blob).decode() if blob!=last else '-',flush=True)
        last=blob
        return False

    def send(*args):
        data=sys.stdin.readline()
        if not data:
            Gtk.main_quit()
            return False
        event=json.loads(data)
        if 'html' in event:
            policy=("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                    "img-src data:; font-src data:; base-uri 'none'; form-action 'none'; connect-src 'none'")
            web.load_html('<!doctype html><meta http-equiv="Content-Security-Policy" content="'+policy+'">'+event['html'],None)
            GLib.timeout_add(550,frame)
        else:
            if event:
                source="""(event=>{
                if ('scroll' in event) return window.scrollBy(0,event.scroll);
                let node;
                if ('text' in event) {
                  node=document.activeElement;
                  if(!node.matches('input, textarea, select'))return;
                  node.value=event.text;
                }else {
                  node=document.elementFromPoint(event.x,event.y);
                  if(!node)return;
                  if (node.focus) node.focus();
                  if (node.matches('input[type=range]')) {
                    const rect=node.getBoundingClientRect(), left=+(node.min||0);
                    node.value=left+((event.x-rect.x)/rect.width)*(+(node.max||100)-left);
                  }else {
                    if (node.dispatchEvent) node.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,clientX:event.x,clientY:event.y}));
                    return
                  }
                }
                for (const kind of ['input','change']) node.dispatchEvent(new Event(kind,{bubbles:true}));
                })("""+json.dumps(event)+")"
                web.evaluate_javascript(source,-1,None,None,None,None)
            GLib.timeout_add(85,frame)
        return True
    GLib.io_add_watch(sys.stdin,GLib.IO_IN|GLib.IO_HUP,send)
    def watchdog():
        # JSC reserves large virtual ranges, so watch the process namespace's
        # resident memory instead of using a small virtual address-space limit.
        total=0
        for path in Path('/proc').glob('[0-9]*/statm'):
            try:
                total+=int(path.read_text().split()[1])*os.sysconf('SC_PAGE_SIZE')
            except (OSError,ValueError,IndexError):
                continue
        if total>768*1024**2:
            Gtk.main_quit()
            return False
        return True
    GLib.timeout_add(300,watchdog)
    GLib.timeout_add_seconds(600,lambda:Gtk.main_quit())
    Gtk.main()


_live={}
_lock=threading.Lock()


class Preview:
    def __init__(self,cid):
        env={'HOME':'/tmp','LANG':'C.UTF-8','PATH':'/usr/bin','XDG_RUNTIME_DIR':'/tmp',
             'GTK_THEME':'Adwaita','GDK_BACKEND':'broadway','BROADWAY_DISPLAY':':1',
             'GSETTINGS_BACKEND':'memory','LIBGL_ALWAYS_SOFTWARE':'1','WEBKIT_DISABLE_COMPOSITING_MODE':'1'}
        args=['/usr/bin/prlimit','--cpu=120','--fsize=33554432','--core=0','--','/usr/bin/bwrap',
              '--unshare-all','--new-session','--die-with-parent','--cap-drop','ALL',
              '--ro-bind','/usr/lib','/usr/lib','--ro-bind','/usr/lib64','/usr/lib64',
              '--ro-bind','/usr/share','/usr/share','--ro-bind','/usr/bin/python3.13','/usr/bin/python3.13',
              '--ro-bind','/usr/bin/broadwayd','/usr/bin/broadwayd','--ro-bind','/usr/bin/sleep','/usr/bin/sleep',
              '--ro-bind','/usr/bin/dash','/usr/bin/sh','--symlink','usr/bin','/bin','--symlink','usr/lib','/lib',
              '--symlink','usr/lib64','/lib64','--ro-bind','/etc/fonts','/etc/fonts',
              '--ro-bind',str(Path(__file__).resolve()),'/preview.py','--dir','/run','--dir','/var',
              '--size','134217728','--tmpfs','/tmp','--dev','/dev','--proc','/proc','--chdir','/tmp',
              '--remount-ro','/','--','/bin/sh','-c',
              'broadwayd :1 >/dev/null 2>&1 & sleep .1; exec /usr/bin/python3.13 -IB /preview.py']
        self.cid=cid
        self.last=time.monotonic()
        self.io=threading.Lock()
        self.proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                   bufsize=0,env=env)
        os.set_blocking(self.proc.stdin.fileno(),False)

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(timeout=5)
        self.proc.stdin.close()
        self.proc.stdout.close()

    def frame(self,event):
        self.last=time.monotonic()
        until=self.last+9
        payload=memoryview((json.dumps(event,ensure_ascii=False)+'\n').encode())
        while payload:
            if not select.select([],[self.proc.stdin],[],max(0,until-time.monotonic()))[1]:
                raise TimeoutError()
            payload=payload[os.write(self.proc.stdin.fileno(),payload):]
        image=bytearray()
        while len(image)<1500000:
            if not select.select([self.proc.stdout],[],[],max(0,until-time.monotonic()))[0]:
                raise TimeoutError()
            chunk=os.read(self.proc.stdout.fileno(),65536)
            if not chunk:
                raise BrokenPipeError()
            image.extend(chunk)
            if image.endswith(b'\n'):
                if image==b'-\n':
                    return ''
                if image.startswith(b'/9j/') and re.fullmatch(rb'[A-Za-z0-9+/=]+\n',image):
                    return image[:-1].decode()
                break
        raise ValueError()


def _expire(key):
    with _lock:
        item=_live.get(key)
        if not item:
            return
        if time.monotonic()-item.last>25 or item.proc.poll() is not None:
            _live.pop(key)
            item.close()
            return
    timer=threading.Timer(15,_expire,args=(key,))
    timer.daemon=True
    timer.start()


def api(cid,data):
    if data.get('_desktop') is not True:
        raise ValueError('Run a local HTML preview on the desktop.')
    key=data.get('session')
    if not key:
        text=data.get('content')
        if not isinstance(text,str) or not text or len(text.encode())>131072:
            raise ValueError('Enter up to 128 KiB of HTML.')
        with _lock:
            if len(_live)>=3:
                raise ValueError('Close another live preview first.')
            key=secrets.token_hex(24)
            item=_live[key]=Preview(cid)
        _expire(key)
        event={'html':text}
    else:
        with _lock:
            item=_live.get(key) if isinstance(key,str) else None
            if not item or item.cid!=cid:
                raise ValueError('Preview closed. Start a new preview.')
            if data.get('close'):
                _live.pop(key)
                with item.io:
                    item.close()
                return {}
        event=data.get('event') or {}
        if not isinstance(event,dict) or not (
            event=={} or (set(event)=={'text'} and isinstance(event['text'],str) and len(event['text'])<=1000)
            or (set(event)=={'scroll'} and type(event['scroll']) is int and abs(event['scroll'])<=1000)
            or (set(event)=={'x','y'} and all(type(v) is int and 0<=v<=900 for v in event.values()))):
            raise ValueError('Unknown preview input.')
    try:
        with item.io:
            return {'session':key,'frame':item.frame(event)}
    except (OSError,ValueError):
        with _lock:
            if _live.pop(key,None):
                item.close()
        raise ValueError('Preview ended. Check Broadway and Bubblewrap, then restart the preview.') from None


if __name__=='__main__':
    _worker()
