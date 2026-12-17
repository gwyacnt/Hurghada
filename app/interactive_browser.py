"""A separate manual WebKit window. The only output is text reviewed in GTK."""
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence


_READ = r"""(() => {
    const selected = String(getSelection()).trim();
    if (selected) return selected.slice(0, 10000);
    const pieces = [];
    let n = 0;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode() && n < 10000) {
        const node = walker.currentNode, parent = node.parentElement;
        if (!parent || parent.closest('form,script,style,noscript,input,textarea,select,button,[contenteditable],[hidden],[aria-hidden=true]')) continue;
        if (!parent.getClientRects().length || getComputedStyle(parent).visibility !== 'visible') continue;
        const text = node.nodeValue.trim();
        if (text) {pieces.push(text); n += text.length + 1}
    }
    return pieces.join('\n').slice(0, 10000)
})()"""


def allowed(uri):
    """The website may have authentication parameters. Never transfer its URL."""
    try:
        parts = urlsplit(uri)
        return parts.scheme == 'https' and evidence._public_url('https://' + parts.netloc + '/')
    except (ValueError, TypeError):
        return False


def main(url):
    import gi
    gi.require_version('Gtk', '3.0')
    gi.require_version('WebKit2', '4.1')
    from gi.repository import Gtk, WebKit2

    if not evidence._public_url(url):
        raise ValueError('Enter a public HTTPS page.')
    context = WebKit2.WebContext.new_ephemeral()
    context.set_sandbox_enabled(True)
    view = WebKit2.WebView.new_with_context(context)
    settings = view.get_settings()
    settings.set_javascript_can_open_windows_automatically(False)
    settings.set_allow_file_access_from_file_urls(False)
    settings.set_allow_universal_access_from_file_urls(False)
    settings.set_enable_write_console_messages_to_stdout(False)
    settings.set_enable_javascript(True)
    window = Gtk.Window(title='Hurghada · Private browser')
    window.set_default_size(1120, 780)
    window.connect('destroy', lambda *_: Gtk.main_quit())
    container = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    toolbar = Gtk.Box(spacing=8, margin=8)
    window.add(container)
    container.pack_start(toolbar, False, False, 0)
    container.pack_start(view, True, True, 0)
    address = Gtk.Label(label='Loading…', selectable=True)
    back = Gtk.Button(label='Back')
    back.connect('clicked', lambda *_: view.go_back())
    share = Gtk.Button(label='Review text for chat', sensitive=False)
    toolbar.pack_start(back, False, False, 0)
    toolbar.pack_start(address, True, True, 0)
    toolbar.pack_end(share, False, False, 0)
    output = {}

    def policy(_view, decision, kind):
        if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            if allowed(uri):
                return False
        elif kind == WebKit2.PolicyDecisionType.RESPONSE:
            if decision.is_mime_type_supported():
                return False
        decision.ignore()
        return True

    def loaded(tab, event):
        uri = tab.get_uri() or ''
        ready = event == WebKit2.LoadEvent.FINISHED and allowed(uri)
        share.set_sensitive(ready)
        address.set_text(('https://' + urlsplit(uri).netloc if allowed(uri) else 'Loading…') + ' · Private session')

    def review(tab, task):
        share.set_sensitive(True)
        try:
            text = tab.evaluate_javascript_finish(task).to_string()
        except Exception:
            address.set_text('Could not read the page. Select visible text and try again.')
            return
        dialog = Gtk.Dialog(title='Review page text', transient_for=window, modal=True)
        dialog.set_default_size(760, 560)
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Use locally and close browser', Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.pack_start(Gtk.Label(label='Remove personal details and secrets. Only this text goes to the local model.'),
                        False, False, 12)
        editor = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, margin=10)
        buffer = editor.get_buffer()
        buffer.set_text(text[:10000])
        scroll = Gtk.ScrolledWindow()
        scroll.add(editor)
        area.pack_start(scroll, True, True, 0)
        dialog.show_all()
        if dialog.run() == Gtk.ResponseType.OK:
            value = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False).strip()
            if value:
                output['text'] = value[:10000]
        dialog.destroy()
        if output:
            window.destroy()

    def collect(*_):
        share.set_sensitive(False)
        view.evaluate_javascript(_READ, -1, 'hurghada.visible-text', None, None, review)

    share.connect('clicked', collect)
    context.connect('download-started', lambda _, download: download.cancel())
    view.connect('permission-request', lambda _, request: (request.deny(), True)[1])
    view.connect('run-file-chooser', lambda _, request: (request.cancel(), True)[1])
    view.connect('decide-policy', policy)
    view.connect('load-changed', loaded)
    view.load_uri(url)
    window.show_all()
    Gtk.main()
    return output


if __name__ == '__main__':
    print(json.dumps(main(sys.stdin.readline().strip())))
