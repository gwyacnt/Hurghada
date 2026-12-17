"""Per-chat, append-only document history and explicit, desktop-only Git actions."""
import csv
import difflib
import html
from html.parser import HTMLParser
import io
import os
from pathlib import Path
import re
import secrets
import shlex
import sqlite3
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

import control
import canvas_formats
import canvas_code
from flowchart import render_flowchart

_FORMATS = {'markdown': 'md', 'code': 'txt', 'html': 'html', 'diagram': 'txt', 'svg': 'svg', 'csv': 'csv', 'slides': 'pptx', 'photo': 'png'}
_LIMIT = 128 * 1024


class _Preview(HTMLParser):
    """Rebuild only inert formatting. No URLs, custom tags, CSS, forms or handlers."""
    tags = set('p h1 h2 h3 h4 h5 h6 pre code kbd samp b i u em strong s mark small sub sup '
               'ol ul li dl dt dd div span article header footer blockquote table thead tbody '
               'tr th td caption details summary section figure figcaption'.split())
    skip = {'script', 'style', 'title', 'template', 'iframe', 'object', 'noscript'}

    def __init__(self):
        super().__init__()
        self.output = []
        self.stack = []
        self.hidden = None

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            return
        if tag in self.skip:
            self.hidden = tag
        elif tag in ('br', 'hr'):
            self.output.append('<' + tag + '>')
        elif tag in self.tags and len(self.stack) < 60:
            self.output.append('<' + tag + '>')
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            if self.hidden == tag:
                self.hidden = None
        elif tag in self.stack:
            while self.stack:
                item = self.stack.pop()
                self.output.append('</' + item + '>')
                if item == tag:
                    break

    def handle_data(self, data):
        if not self.hidden:
            self.output.append(html.escape(data))

    def result(self, text):
        self.feed(text)
        self.close()
        if self.stack:
            self.handle_endtag(self.stack[0])
        return ''.join(self.output)


def _svg(text):
    """Render a static SVG subset, never embedding user markup verbatim."""
    if '<!' in text:
        raise ValueError('Remove declarations and entities from the SVG.')
    try:
        tree = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError('Check the SVG markup.') from exc
    svg = '{http://www.w3.org/2000/svg}'
    tags = {'svg', 'g', 'rect', 'circle', 'ellipse', 'line', 'polygon', 'polyline',
            'path', 'text', 'tspan', 'title', 'desc'}
    geometry = set('viewBox width height x y x1 y1 x2 y2 cx cy rx ry r points dx dy '
                   'stroke-width stroke-dasharray font-size font-weight fill-opacity opacity'.split())
    attributes = {
        'fill': r'#[A-Fa-f0-9]{3,8}|[a-zA-Z]{1,25}',
        'stroke': r'#[A-Fa-f0-9]{3,8}|[a-zA-Z]{1,25}',
        'text-anchor': r'start|middle|end',
        'd': r'[MmZzLlHhVvCcSsQqTtAa0-9., +\-\neE]+',
        'transform': r'(?:translate|rotate|scale|matrix)\([0-9., +\-]+\)'
    }
    count = 0

    def rebuild(node, depth):
        nonlocal count
        count += 1
        if depth > 30 or count > 800:
            raise ValueError('Use a smaller SVG with up to 800 shapes and groups.')
        tag = node.tag.removeprefix(svg)
        if tag not in tags or (tag == 'svg') != (depth == 0):
            raise ValueError('Use an SVG with static shapes, groups, paths and labels only.')
        safe = ET.Element(tag)
        for key, value in node.attrib.items():
            rule = r'[0-9., +\-eE%]+' if key in geometry else attributes.get(key)
            if rule and len(value) < 12000 and re.fullmatch(rule, value):
                safe.set(key, value)
        if tag in ('text', 'title', 'desc', 'tspan'):
            safe.text = node.text
        for child in node:
            copy = rebuild(child, depth + 1)
            if tag in ('text', 'tspan'):
                copy.tail = child.tail
            safe.append(copy)
        return safe

    result = rebuild(tree, 0)
    result.set('xmlns', svg[1:-1])
    return ET.tostring(result, encoding='unicode')


def preview(fmt, text, render):
    if fmt == 'svg':
        return _svg(text)

    if fmt == 'diagram':
        chain = re.sub(r'^\s*(graph|flowchart)\s+(LR|TD|TB)\s*\n', '', text, flags=re.I)
        diagram = render_flowchart(chain.replace('-->', '->'))
        if not diagram:
            raise ValueError('Use a chain of 2–10 steps, for example “Start -> Check -> Finish”.')
        return diagram
    if fmt == 'csv':
        output = ['<table>']
        try:
            for index, row in enumerate(csv.reader(io.StringIO(text))):
                if index >= 1000 or len(row) > 100:
                    raise ValueError('Table preview supports up to 1,000 rows and 100 columns.')
                tag = 'td' if index else 'th'
                output.append('<tr>' + ''.join('<'+tag+'>'+html.escape(value)+'</'+tag+'>' for value in row) + '</tr>')
        except csv.Error as exc:
            raise ValueError('Check the CSV format.') from exc
        return ''.join(output) + '</table>'
    if fmt == 'code':
        return '<pre><code>' + html.escape(text) + '</code></pre>'
    try:
        return _Preview().result(render(text) if fmt == 'markdown' else text)
    except AssertionError as exc:
        raise ValueError('Check the HTML syntax.') from exc


def _init(c):
    c.execute('''CREATE TABLE IF NOT EXISTS canvas_versions(
        chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
        doc TEXT NOT NULL, rev INTEGER NOT NULL, title TEXT NOT NULL, format TEXT NOT NULL,
        content TEXT NOT NULL, created REAL NOT NULL, PRIMARY KEY(chat_id,doc,rev))''')


def _read(c, cid, doc, rev):
    if not isinstance(doc, str) or not re.fullmatch(r'[0-9a-f]{32}', doc) or not re.fullmatch(r'[1-9][0-9]{0,8}', str(rev)):
        raise ValueError('Choose a valid document version.')
    row = c.execute('''SELECT doc,rev,title,format,content,created FROM canvas_versions
                       WHERE chat_id=? AND doc=? AND rev=?''', (cid, doc, rev)).fetchone()
    if not row:
        raise ValueError('This version is no longer available.')
    return dict(zip(('doc', 'rev', 'title', 'format', 'content', 'created'), row))


def download(c, cid, doc, rev, export=''):
    _init(c)
    item = _read(c, cid, doc, rev)
    name = re.sub(r'[^A-Za-z0-9._ -]+', '_', item['title']).strip(' .') or 'Canvas'
    if item['format']=='slides':
        export='pptx'
    if item['format']=='photo':
        return Path(name).stem+'.png', canvas_formats.image(c,cid,item['content'])
    if export:
        if export not in {'markdown':('docx','pdf'),'csv':('xlsx',),'slides':('pptx',)}.get(item['format'],()):
            raise ValueError('Unsupported export format.')
        return Path(name).stem+'.'+export, canvas_formats.office(item,export)
    if not re.search(r'\.[A-Za-z0-9]{1,12}$', name):
        name += '.' + _FORMATS[item['format']]
    return name, item['content'].encode()


def _save(c, cid, data):
    doc, rev = data.get('doc'), data.get('rev')
    if not doc:
        doc, rev = secrets.token_hex(16), 0
    elif (not isinstance(doc, str) or type(rev) is not int or not 1 <= rev < 999999999 or
          not c.execute('SELECT 1 FROM canvas_versions WHERE chat_id=? AND doc=? AND rev=?', (cid, doc, rev)).fetchone()):
        raise ValueError('Reopen the document before saving.')
    title = data.get('title')
    if not isinstance(title, str) or not title.strip() or len(title) > 120 or '\0' in title:
        raise ValueError('Give the document a title of 1–120 characters.')
    # The unique key protects the save even if two windows submit the same base revision.
    try:
        with c:
            c.execute('INSERT INTO canvas_versions VALUES(?,?,?,?,?,?,?)',
                      (cid, doc, rev + 1, title.strip(), data['format'], data['content'], time.time()))
    except sqlite3.IntegrityError as exc:
        raise ValueError('A newer version exists. Save your changes as a copy or reopen the document.') from exc
    return _read(c, cid, doc, rev + 1)


def _diff(before, after):
    # Avoid quadratic behavior on long, repetitive documents.
    left, right = before.splitlines(True), after.splitlines(True)
    if len(left) * len(right) > 5_000_000:
        raise ValueError('This document is too long to compare here. Export both versions to compare locally.')
    return ''.join(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n'
                   for line in difflib.unified_diff(left, right, 'saved', 'editor'))


def api(c, data, review, render):
    cid, op = data.get('id'), data.get('action')
    if not isinstance(cid, str) or not c.execute('SELECT 1 FROM chats WHERE id=?', (cid,)).fetchone():
        raise ValueError('Choose an existing chat first.')
    if op in ('changes', 'stage', 'unstage', 'discard', 'worktree', 'run', 'apply', 'branch', 'switch', 'rename', 'deleteBranch', 'terminal', 'tree', 'file', 'fileDiff'):
        return _workspace(c, cid, op, data, review)
    _init(c)
    if op == 'live':
        import canvas_preview
        return canvas_preview.api(cid,data)
    if op == 'images':
        return {'images':canvas_formats.images(c,cid)}
    if op == 'list':
        rows = c.execute('''SELECT doc,rev,title,format,created FROM canvas_versions v WHERE chat_id=?
            AND rev=(SELECT max(rev) FROM canvas_versions WHERE chat_id=v.chat_id AND doc=v.doc)
            ORDER BY created DESC''', (cid,))
        return {'documents': [dict(zip(('doc', 'rev', 'title', 'format', 'created'), row)) for row in rows]}
    if op == 'read':
        return _read(c, cid, data['doc'], data['rev'])
    text, fmt = data.get('content'), data.get('format')
    if (not isinstance(fmt, str) or fmt not in _FORMATS or not isinstance(text, str) or '\0' in text or len(text.encode()) > _LIMIT):
        raise ValueError('Use a supported text format up to 128 KiB.')
    if op == 'preview':
        if fmt == 'csv':
            rows,values=canvas_formats.sheet(text)
            return {'html':preview(fmt,text,render),'rows':rows,'values':values}
        if fmt == 'slides':
            return {'slides':canvas_formats.slides(text)}
        if fmt == 'photo':
            return {'photo':canvas_formats.image(c,cid,text,True)}
        return {'html': preview(fmt, text, render)}
    if op == 'diff':
        return {'diff': _diff(_read(c, cid, data['doc'], data['rev'])['content'], text)}
    if op == 'save':
        if fmt == 'photo':
            canvas_formats.image_recipe(c,cid,text)
        return _save(c, cid, data)
    raise ValueError('Unknown canvas action.')


def _git(path, *args, patch=None):
    cmd = ['git', '--no-pager', '--no-optional-locks', '-c', 'core.hooksPath=/dev/null',
           '-c', 'core.fsmonitor=false', '-c', 'color.ui=false', '-C', str(path), *args]
    env = {k: os.environ[k] for k in ('HOME', 'PATH', 'LANG') if k in os.environ}
    env.update(GIT_TERMINAL_PROMPT='0', GIT_PAGER='cat', GIT_NO_LAZY_FETCH='1', GIT_ALLOW_PROTOCOL='file')
    try:
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            result = subprocess.run(cmd, input=(patch or '').encode(), stdout=output, stderr=errors,
                                    timeout=30, env=env)
            if result.returncode and not (result.returncode == 1 and '--no-index' in args):
                errors.seek(0)
                raise ValueError(errors.read(300).decode(errors='replace') or 'Git could not finish this action.')
            if output.tell() > 512 * 1024:
                raise ValueError('This Git output exceeds 512 KiB. Narrow the changes in your terminal.')
            output.seek(0)
            return output.read().decode()
    except UnicodeDecodeError as exc:
        raise ValueError('This diff contains non-UTF-8 data. Review it in your terminal.') from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError('Check the Git installation and repository path, then retry.') from exc


def _untracked(path, room):
    # No intent-to-add or other changes to the index during inspection. Hidden
    # paths, binary files and large changes remain in the Git status summary.
    names = _git(path, 'ls-files', '--others', '--exclude-standard', '-z').split('\0')
    files = []
    for name in names[:64]:
        if not name or any(part.startswith('.') for part in Path(name).parts):
            continue
        target = path / name
        try:
            if (not target.is_relative_to(path) or target.resolve() != target
                    or not target.is_file() or target.stat().st_size > min(room, _LIMIT)):
                continue
            entry = _git(path, 'diff', '--no-index', '--no-color', '--no-ext-diff', '--no-textconv',
                         '--src-prefix=a/', '--dst-prefix=b/', '--', '/dev/null', name)
        except (OSError, ValueError):
            continue
        length = len(entry.encode())
        if not entry.startswith('diff --git ') or '\n@@ ' not in entry or length > min(room, _LIMIT):
            continue
        files.append({'patch': entry, 'editable': True, 'new': True})
        room -= length
    return files


def _patches(path, staged):
    args = ('--cached',) if staged else ()
    text = _git(path, 'diff', '--no-ext-diff', '--no-color', '--no-textconv', '--no-renames',
                '--src-prefix=a/', '--dst-prefix=b/', *args, '--')
    result = []
    for entry in re.split(r'(?m)(?=^diff --git )', text):
        if not entry:
            continue
        header, *hunks = re.split(r'(?m)(?=^@@ )', entry)
        if len(result) + max(len(hunks), 1) > 400:
            raise ValueError('More than 400 Git changes. Review this repository in your terminal.')
        if not hunks or re.search(r'(?m)^(new file|deleted file|old mode|new mode|index .* 160000)', header):
            # Creation, deletion, mode changes and binary changes must never be split.
            if entry.startswith('diff --git '):
                result.append({'patch': entry, 'editable': bool(hunks and ' 160000' not in header)})
        else:
            result.extend({'patch': header + h, 'editable': True} for h in hunks)
    if not staged:
        result.extend(_untracked(path, 512 * 1024 - len(text.encode())))
    return result


def _workspace(c, cid, op, data, review):
    if data.get('_desktop') is not True or not review:
        raise ValueError('Open this workspace on the desktop.')
    epoch = control.revision()
    mode = control.state(c, cid)['mode']
    if mode not in ('ask', 'full'):
        raise ValueError('Enable desktop access in chat settings first.')
    if data.get('watch') and mode!='full':
        raise ValueError('Live refresh stopped. Review desktop permissions.')
    path = data.get('path')
    if not isinstance(path, str) or not path.startswith('/') or not path.isprintable():
        raise ValueError('Enter an absolute path to the repository root.')
    root = Path(path)
    labels = {'changes': 'Inspect Git changes', 'stage': 'Stage change', 'unstage': 'Unstage change',
              'discard': 'Discard unstaged change', 'run': 'Run command', 'worktree': 'Create worktree',
              'apply': 'Apply patch', 'branch':'Create and switch branch', 'switch':'Switch branch',
              'rename':'Rename current branch', 'deleteBranch':'Delete merged branch',
              'tree':'Browse directory', 'file':'Read file', 'fileDiff':'Compare file', 'terminal':'Open terminal'}
    command = str(root)
    if op == 'run':
        script = data.get('command')
        if (not isinstance(script, str) or not script.strip() or len(script) > 12000
                or any(not x.isprintable() and x not in '\n\t' for x in script)):
            raise ValueError('Enter a valid command.')
        command = 'cd -- ' + shlex.quote(str(root)) + ' && (\n' + script + '\n)'
    elif op == 'worktree':
        name = data.get('name')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,62}', name):
            raise ValueError('Use a new branch name with letters, digits, hyphens or underscores.')
        dest = Path.home() / '.codex' / 'worktrees' / name / root.name
        command = shlex.join(['git', '-C', str(root), 'worktree', 'add', '-b', name, str(dest), 'HEAD'])
    elif op in ('branch','switch','rename','deleteBranch'):
        name=data.get('name')
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,100}',name):
            raise ValueError('Use a valid local branch name.')
        args={'switch':['switch','--no-guess',name],'branch':['switch','-c',name],
              'rename':['branch','-m',name],'deleteBranch':['branch','-d',name]}[op]
        command=shlex.join(['git','-C',str(root),*args])
    elif op in ('tree','file','fileDiff'):
        relative=canvas_code.relative(data.get('relative'))
        command=str(root/relative)
    elif op=='terminal':
        if mode!='full':
            raise ValueError('A continuous terminal needs full desktop access. Use Run command for individual reviews.')
        if data.get('session'):
            return canvas_code.terminal(root,cid,epoch,data)
        command='cd -- '+shlex.quote(str(root))+' && bash --noprofile --norc -i'
    elif op != 'changes':
        patch = data.get('patch')
        if not isinstance(patch, str) or not patch or len(patch.encode()) > _LIMIT or '\0' in patch:
            raise ValueError('Provide a unified diff up to 128 KiB.')
        command += '\n\n' + patch
    if mode == 'ask' or op in ('discard', 'apply', 'deleteBranch', 'terminal'):
        info = 'This permanently discards the selected change.' if op == 'discard' else 'Run this action in the local repository?'
        if op=='terminal':
            info='Open an interactive shell with your desktop permissions? Commands you type run immediately until you close the shell.'
        if not review(labels[op], info, labels[op], command=command):
            raise ValueError('Action declined.')

    def check():
        if epoch != control.revision() or control.state(c, cid)['mode'] != mode:
            raise ValueError('Desktop access changed. Review the action again.')

    check()
    if root.resolve() != root:
        raise ValueError('Enter the canonical path to your Git directory without symlinks or parent traversals.')
    if Path(_git(root, 'rev-parse', '--show-toplevel').rstrip('\n')) != root:
        raise ValueError('Choose the top-level repository directory.')
    check()
    if op in ('tree','file','fileDiff'):
        result=canvas_code.explore(root,relative,op=='tree')
        if op=='fileDiff':
            text=data.get('content')
            if not isinstance(text,str) or len(text.encode())>_LIMIT or '\0' in text or not re.fullmatch(r'[A-Za-z0-9._ /-]+',str(relative)):
                raise ValueError('Choose a text file with a simple path and up to 128 KiB of content.')
            patch=_diff(result['content'],text)
            if patch:
                patch=('diff --git a/{0} b/{0}\n--- a/{0}\n+++ b/{0}\n'.format(relative)+patch.split('\n',2)[-1])
            result={'patch':patch}
    elif op=='terminal':
        result=canvas_code.terminal(root,cid,epoch,data)
    elif op in ('branch','switch','rename','deleteBranch'):
        _git(root,'check-ref-format','--branch',name)
        check()
        _git(root,*args)
        result={'ok':True}
    elif op == 'changes':
        result = {'mode':mode, 'branches':_git(root,'branch','--format=%(refname:short)').splitlines(),
                  'tests':canvas_code.tests(root), 'status': _git(root, 'status', '--short', '--branch'),
                  'trees': _git(root, 'worktree', 'list'),
                  'staged': _patches(root, True), 'unstaged': _patches(root, False)}
    elif op == 'run':
        result = {'output': control.run_regular(command)}
    elif op == 'worktree':
        if dest.resolve() != dest:
            raise ValueError('Worktree location must not be a symbolic link.')
        _git(root, 'worktree', 'add', '-b', name, str(dest), 'HEAD')
        result = {'path': str(dest)}
    else:
        if op != 'apply' and not any(p['editable'] and p['patch'] == patch
                                     and not (op == 'discard' and p.get('new'))
                                     for p in _patches(root, op == 'unstage')):
            raise ValueError('The selected change has moved. Refresh the diff before continuing.')
        options = {'stage': ['--cached'], 'unstage': ['--cached', '--reverse'],
                   'discard': ['--reverse'], 'apply': []}[op]
        check()
        _git(root, 'apply', '--whitespace=nowarn', *options, '-', patch=patch)
        result = {'ok': True}
    check()
    return result
