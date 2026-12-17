"""One ephemeral WebKit tab. Only receives rebuilt, inert markup, never a URL."""
import json
import sys

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('WebKit2', '4.1')
from gi.repository import GLib, Gtk, WebKit2


# Only this script can interact with the rebuilt document. No page or model code.
_READ = r"""(() => {
    for (const summary of document.querySelectorAll('details:not([open]) > summary'))
        summary.click();
    const text = document.body.innerText.replace(/\n{3,}/g, '\n\n').trim();
    return JSON.stringify({
        title: document.title.slice(0, 180),
        text: text.slice(0, 100000),
        links: Array.from(document.querySelectorAll('a[data-link]'), a =>
            [Number(a.dataset.link), a.innerText.trim().slice(0, 110)]).slice(0, 100)
    });
})()"""


def main():
    html = sys.stdin.read()
    context = WebKit2.WebContext.new_ephemeral()
    view = WebKit2.WebView.new_with_context(context)
    settings = view.get_settings()
    settings.set_auto_load_images(False)
    settings.set_enable_html5_local_storage(False)
    settings.set_enable_webgl(False)
    settings.set_enable_javascript_markup(False)
    window = Gtk.OffscreenWindow()
    window.set_default_size(1100, 800)
    window.add(view)
    window.show_all()
    result = []

    def finished(tab, task):
        try:
            result.append(json.loads(tab.evaluate_javascript_finish(task).to_string()))
        finally:
            Gtk.main_quit()

    def loaded(tab, event):
        if event == WebKit2.LoadEvent.FINISHED:
            tab.evaluate_javascript(_READ, -1, None, None, None, finished)

    view.connect('load-changed', loaded)
    view.load_html(html, 'about:blank')
    GLib.timeout_add_seconds(8, Gtk.main_quit)
    Gtk.main()
    window.destroy()
    if not result:
        sys.exit(1)
    print(json.dumps(result[0]))


if __name__ == '__main__':
    main()
