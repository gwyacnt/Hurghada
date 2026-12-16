#!/usr/bin/python3
"""A single-instance GTK desktop window using a private, ephemeral WebKit context."""
import os, sys, time, secrets, hashlib, hmac, subprocess, threading, urllib.request, json
from pathlib import Path
from urllib.parse import urlparse
import gi
gi.require_version('Gtk','3.0')
gi.require_version('WebKit2','4.1')
from gi.repository import Gtk, WebKit2, Gio, GLib, Gdk
ROOT=Path(__file__).resolve().parent
BASE='http://127.0.0.1:18765'
os.umask(0o077)
GLib.set_application_name('Local AI')
GLib.set_prgname('org.localai.Workspace')

def proof():
    msg=str(int(time.time()))+'.'+secrets.token_hex(16)
    return msg+'.'+hmac.new((ROOT/'data/web.key').read_bytes().strip(),msg.encode(),'sha256').hexdigest()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):return None

def verified_backend(opener):
    # Authenticate the local service before delivering a one-use sign-in proof.
    challenge=secrets.token_hex(32)
    expected=hmac.new((ROOT/'data/web.key').read_bytes().strip(),b'workspace-ready:'+challenge.encode(),'sha256').hexdigest()
    with opener.open(BASE+'/ready?challenge='+challenge,timeout=1) as r:
        return r.geturl().startswith(BASE+'/ready?') and hmac.compare_digest(str(json.loads(r.read(512)).get('signature','')),expected)

class Workspace(Gtk.Application):
    def __init__(self):
        super().__init__(application_id='org.localai.Workspace',flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.window=None
    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.ready=Gio.SimpleAction.new_stateful('status',None,GLib.Variant('s','starting'))
        self.ready.set_enabled(False)
        self.add_action(self.ready)
        close=Gio.SimpleAction.new('quit',None)
        close.connect('activate',lambda *_:self.quit())
        self.add_action(close)
    def loaded(self,web,event):
        if event==WebKit2.LoadEvent.FINISHED:
            self.checks=0
            GLib.timeout_add(450,self.check)
    def check(self):
        if not self.window:return False
        def done(view,res,*args):
            try:state=view.evaluate_javascript_finish(res).to_string()
            except Exception:state='starting'
            if state=='true':state='ready'
            elif state not in ['ready','failed']:state='starting'
            self.ready.set_state(GLib.Variant('s',state))
            self.checks+=1
            if state=='starting' and self.checks<30:GLib.timeout_add(500,self.check)
        self.web.evaluate_javascript("document.body.dataset.ready || 'starting'",-1,None,None,None,done,None)
        return False
    def do_activate(self):
        if self.window:
            self.window.present()
            threading.Thread(target=self.ensure,daemon=True,args=(False,)).start()
            return
        self.window=Gtk.ApplicationWindow(application=self,title='Local AI')
        self.window.set_default_size(1200,820)
        self.window.set_size_request(440,440)
        self.window.set_icon_from_file(str(ROOT/'logo.svg'))
        self.window.connect('destroy',self.gone)
        ctx=WebKit2.WebContext.new_ephemeral()
        ctx.connect('download-started',self.download)
        self.web=WebKit2.WebView.new_with_context(ctx)
        settings=self.web.get_settings()
        settings.set_enable_developer_extras(False)
        settings.set_enable_write_console_messages_to_stdout(False)
        settings.set_enable_media_stream(True)
        settings.set_enable_webaudio(True)
        settings.set_allow_file_access_from_file_urls(False)
        settings.set_allow_universal_access_from_file_urls(False)
        settings.set_javascript_can_open_windows_automatically(False)
        settings.set_enable_page_cache(False)
        self.web.connect('decide-policy',self.policy)
        self.web.connect('permission-request',self.permission)
        self.web.connect('load-failed',self.failed)
        self.web.connect('load-changed',self.loaded)
        self.web.connect('web-process-terminated',self.recover)
        self.window.add(self.web)
        self.window.connect('key-press-event',self.key)
        self.window.show_all()
        threading.Thread(target=self.ensure,daemon=True,args=(True,)).start()
    def gone(self,*args):
        self.window=None
        # The local user explicitly grants desktop rights for one signed-in window.
        try:
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
            if not verified_backend(opener):return
            req=urllib.request.Request(BASE+'/api/close-window',data=json.dumps({'proof':proof()}).encode(),headers={'Origin':BASE,'X-Local-AI':'desktop'})
            with opener.open(req,timeout=1):pass
        except Exception:pass
    def key(self,w,e):
        if e.state & Gdk.ModifierType.CONTROL_MASK:
            if e.keyval in (Gdk.KEY_q,Gdk.KEY_w):w.close();return True
            if e.keyval==Gdk.KEY_r:self.load();return True
            if e.keyval in (Gdk.KEY_equal,Gdk.KEY_plus,Gdk.KEY_minus,Gdk.KEY_0):
                self.web.set_zoom_level(1 if e.keyval==Gdk.KEY_0 else min(2,max(.65,self.web.get_zoom_level()+( -.1 if e.keyval==Gdk.KEY_minus else .1))))
                return True
        return False
    def ensure(self,initial):
        try:
            units=['local-ai.service']
            if initial:units.append('local-ai-engine.service')
            subprocess.run(['systemctl','--user','start',*units],timeout=45,check=True)
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
            for _ in range(100):
                try:
                    if verified_backend(opener):
                        GLib.idle_add(self.open_verified)
                        return
                    time.sleep(.12)
                except Exception:time.sleep(.12)
        except Exception:pass
        GLib.idle_add(self.error,'The local chat service did not start. Try opening Local AI again.')
    def load(self):
        if self.window:threading.Thread(target=self.ensure,daemon=True,args=(False,)).start()
        return False
    def open_verified(self):
        if self.window:self.web.load_uri(BASE+'/#'+proof())
        return False
    def recover(self,*args):
        if self.window:GLib.timeout_add(900,self.load)
    def failed(self,web,event,uri,error):
        if 'cancelled' not in str(error).lower() and 'interrupted' not in str(error).lower():
            GLib.idle_add(self.error,'Could not load the local workspace. Press Ctrl+R to retry.')
        return True
    def error(self,message):
        if not self.window:return False
        d=Gtk.MessageDialog(transient_for=self.window,modal=True,message_type=Gtk.MessageType.ERROR,buttons=Gtk.ButtonsType.CLOSE,text=message)
        d.run()
        d.destroy()
        return False
    def permission(self,web,request):
        if isinstance(request,WebKit2.UserMediaPermissionRequest) and request.props.is_for_audio_device and not request.props.is_for_video_device and (web.get_uri() or '').startswith(BASE+'/'):
            request.allow()
        else:request.deny()
        return True
    def policy(self,web,decision,kind):
        if kind==WebKit2.PolicyDecisionType.RESPONSE:
            if 'attachment' in ((decision.get_response().get_http_headers() and decision.get_response().get_http_headers().get_one('Content-Disposition')) or ''):
                decision.download()
                return True
            return False
        if kind not in (WebKit2.PolicyDecisionType.NAVIGATION_ACTION,WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION):return False
        act=decision.get_navigation_action()
        uri=act.get_request().get_uri()
        if uri.startswith(BASE+'/') and (urlparse(uri).path in ['/','/file','/pairing.json']) and kind!=WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:return False
        decision.ignore()
        if act.is_user_gesture() and urlparse(uri).scheme in ['http','https'] and not uri.startswith(BASE+'/'):
            d=Gtk.MessageDialog(transient_for=self.window,modal=True,message_type=Gtk.MessageType.QUESTION,buttons=Gtk.ButtonsType.CANCEL,text='Open this link in your browser?')
            d.format_secondary_text(uri[:1000])
            d.add_button('Open',Gtk.ResponseType.OK)
            result=d.run()
            d.destroy()
            if result==Gtk.ResponseType.OK:Gio.AppInfo.launch_default_for_uri(uri,None)
        return True
    def download(self,ctx,dl):
        dl.connect('decide-destination',self.save)
    def save(self,dl,name):
        d=Gtk.FileChooserNative.new('Save a copy',self.window,Gtk.FileChooserAction.SAVE,'Save','Cancel')
        d.set_current_name(Path(name).name)
        d.set_do_overwrite_confirmation(True)
        d.set_current_folder(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or str(Path.home()))
        if d.run()==Gtk.ResponseType.ACCEPT:
            dl.set_allow_overwrite(True)
            dl.set_destination(Path(d.get_filename()).as_uri())
        else:dl.cancel()
        d.destroy()
        return True

if __name__=='__main__':sys.exit(Workspace().run(sys.argv))
