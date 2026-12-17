"""Small self-contained local MCP server. Run inside the read-only folder sandbox."""
import json
import os
from pathlib import Path
import stat
import sys


def tool(name, description, prop):
    return {'name': name, 'description': description, 'inputSchema': {
        'type': 'object', 'properties': {prop: {'type': 'string'}},
        'required': [prop], 'additionalProperties': False}}


TOOLS = [tool('find_files', 'List relative filenames containing the given text. Empty text lists all.', 'text'),
         tool('read_text', 'Read a UTF-8 text file by relative path. Returns up to 6000 characters.', 'path')]


def call(name, args):
    root = Path('/workspace')
    if name == 'find_files':
        entries = []
        text = args['text'].casefold()
        for folder, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
            for file in sorted(files):
                current = Path(folder, file)
                path = str(current.relative_to(root))
                if not file.startswith('.') and not current.is_symlink() and text in path.casefold():
                    entries.append(path)
                    if len(entries) >= 100:
                        return '\n'.join(entries) + '\nMore files available. Narrow your search.'
        return '\n'.join(entries) or 'No matches.'
    if name == 'read_text':
        path = Path(args['path'])
        if path.is_absolute() or any(p.startswith('.') for p in path.parts):
            raise ValueError()
        current = root
        for part in path.parts:
            current /= part
            if current.is_symlink():
                raise ValueError()
        if not stat.S_ISREG(current.stat().st_mode):
            raise ValueError()
        with current.open('r', encoding='utf-8') as file:
            content = file.read(6001)
        if '\0' in content:
            raise ValueError()
        return content[:6000] + ('\n[truncated]' if len(content) > 6000 else '')
    raise ValueError()


def main():
    for line in sys.stdin:
        request = json.loads(line)
        if 'id' not in request:
            continue
        response = dict(jsonrpc='2.0', id=request['id'])
        method = request['method']
        if method == 'initialize':
            result = {'protocolVersion': '2025-06-18', 'capabilities': {'tools': {}},
                      'serverInfo': {'name': 'Local folder', 'version': '1.0'}}
        elif method == 'tools/list':
            result = {'tools': TOOLS}
        elif method == 'tools/call':
            try:
                params = request['params']
                text = call(params['name'], params.get('arguments', {}))
                result = {'content': [{'type': 'text', 'text': text}]}
            except (KeyError, OSError, TypeError, ValueError, AttributeError):
                result = {'isError': True, 'content': [{'type': 'text', 'text': 'Cannot read that file or path.'}]}
        else:
            response['error'] = {'code': -32601, 'message': 'Method not found'}
            result = None
        if result is not None:
            response['result'] = result
        print(json.dumps(response), flush=True)


if __name__ == '__main__':
    main()
