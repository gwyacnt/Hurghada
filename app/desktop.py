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

TITLEBAR_CSS=b"""
headerbar.local-ai-titlebar {
    min-height: 36px;
    padding: 0 6px;
    border: 0;
    background: #181818;
    box-shadow: none;
    color: #fff;
    text-shadow: none;
}
headerbar.local-ai-titlebar.light { background: #fff; color: #1f1f1f; }
headerbar.local-ai-titlebar .title { color: inherit; font-size: 13px; font-weight: 600; }
headerbar.local-ai-titlebar button.titlebutton {
    min-width: 28px;
    min-height: 28px;
    padding: 0;
    margin: 4px 0;
    border: 0;
    border-radius: 50%;
    background: transparent;
    box-shadow: none;
    color: inherit;
    -gtk-icon-shadow: none;
}
headerbar.local-ai-titlebar button.titlebutton:hover { background: alpha(currentColor, .10); }
headerbar.local-ai-titlebar button.titlebutton:active { background: alpha(currentColor, .18); }
headerbar.local-ai-titlebar button.titlebutton.close:hover { background: #c42b1c; color: #fff; }
headerbar.local-ai-titlebar:backdrop .title,
headerbar.local-ai-titlebar:backdrop button.titlebutton { opacity: .7; }
"""

def titlebar(window,web):
    # Native decorations keep window-manager drag, double-click, menus and resizing.
    bar=Gtk.HeaderBar(title=window.get_title(),has_subtitle=False,show_close_button=True)
    if window.get_settings().get_property('gtk-decoration-layout')=='menu:close':
        bar.set_decoration_layout('menu:minimize,maximize,close')
    style=bar.get_style_context()
    style.add_class('local-ai-titlebar')
    provider=Gtk.CssProvider()
    provider.load_from_data(TITLEBAR_CSS)
    screen=window.get_screen()
    Gtk.StyleContext.add_provider_for_screen(screen,provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def appearance(light):
        if light:style.add_class('light')
        else:style.remove_class('light')
        background=Gdk.RGBA()
        background.parse('#ffffff' if light else '#181818')
        web.set_background_color(background)
    appearance(False)

    # WebKitGTK may omit theme-color notifications. The isolated world observes
    # only the root theme flag, with no message handler exposed to page scripts.
    manager=web.get_user_content_manager()
    world='local-ai-appearance'
    handler=manager.connect('script-message-received::titlebar',
                            lambda _,result:appearance(result.get_js_value().to_boolean()))
    manager.register_script_message_handler_in_world('titlebar',world)
    manager.add_script(WebKit2.UserScript.new_for_world("""
        if (location.origin === %s) {
            const root = document.documentElement;
            const update = () => window.webkit.messageHandlers.titlebar.postMessage(root.dataset.theme === 'light');
            new MutationObserver(update).observe(root, {attributeFilter: ['data-theme']});
            update();
        }
    """ % json.dumps(BASE),WebKit2.UserContentInjectedFrames.TOP_FRAME,
        WebKit2.UserScriptInjectionTime.END,world,None,None))
    def cleanup(*_):
        manager.disconnect(handler)
        manager.unregister_script_message_handler_in_world('titlebar',world)
        Gtk.StyleContext.remove_provider_for_screen(screen,provider)
    bar.connect('destroy',cleanup)
    return bar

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
        self.window.set_titlebar(titlebar(self.window,self.web))
        settings=self.web.get_settings()
        settings.set_enable_developer_extras(False)
        settings.set_enable_write_console_messages_to_stdout(False)
        settings.set_enable_media_stream(False)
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
        if e.state & Gdk.ModifierType.MOD1_MASK:return False
        if e.keyval==Gdk.KEY_F11:
            if w.get_window().get_state() & Gdk.WindowState.FULLSCREEN:w.unfullscreen()
            else:w.fullscreen()
            return True
        if e.state & Gdk.ModifierType.CONTROL_MASK:
            if e.keyval in (Gdk.KEY_q,Gdk.KEY_w):w.close();return True
            if e.keyval==Gdk.KEY_r:self.load();return True
            key={Gdk.KEY_equal:'=',Gdk.KEY_plus:'+',Gdk.KEY_minus:'-',Gdk.KEY_0:'0',
                 Gdk.KEY_KP_Add:'+',Gdk.KEY_KP_Subtract:'-',Gdk.KEY_KP_0:'0'}.get(e.keyval)
            if key:
                def after_zoom(view,result,*_):
                    if not self.window or self.web is not view:return
                    try:
                        if view.evaluate_javascript_finish(result).to_boolean():return
                    except GLib.Error:pass
                    delta=-.1 if key=='-' else .1
                    view.set_zoom_level(1 if key=='0' else min(2,max(.65,view.get_zoom_level()+delta)))
                view_script='Boolean(window.ImageViewer?.zoom('+json.dumps(key)+'))'
                self.web.evaluate_javascript(view_script,-1,None,None,None,after_zoom,None)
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
        # Dictation uses the selected native desktop source, never a WebView default.
        request.deny()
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
