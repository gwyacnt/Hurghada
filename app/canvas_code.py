"""Desktop-only helpers for the code panel. No model or remote entry points."""
import fcntl
import json
import os
from pathlib import Path
import pty
import secrets
import select
import stat
import struct
import subprocess
import sys
import termios
import threading
import time

import control


def relative(value):
    if (not isinstance(value,str) or len(value)>1024 or (value and not value.isprintable())
            or Path(value).is_absolute() or any(p in ('..','.git') for p in Path(value).parts)):
        raise ValueError('Choose a relative path within the repository.')
    return Path(value)


def explore(root,path,directory):
    """Walk with O_NOFOLLOW on every component. Never open devices for reading."""
    flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
    try:
        fd=os.open(root,flags|os.O_DIRECTORY)
        try:
            for i,part in enumerate(path.parts):
                new=os.open(part,flags|(os.O_DIRECTORY if directory or i<len(path.parts)-1 else 0),dir_fd=fd)
                os.close(fd)
                fd=new
            if directory:
                with os.scandir(fd) as entries:
                    items=[]
                    for item in entries:
                        folder=item.is_dir(follow_symlinks=False)
                        if (item.name=='.git' or not item.name.isprintable() or
                                not (folder or item.is_file(follow_symlinks=False))):
                            continue
                        items.append(dict(path=str(path/item.name),directory=folder,name=item.name))
                        if len(items)>2000:
                            raise ValueError('More than 2,000 entries. Choose a subdirectory.')
                return dict(parent=str(path.parent),entries=sorted(items,key=lambda e:(not e['directory'],e['name'].lower())))
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError('Choose a regular file.')
            with os.fdopen(fd,'rb',closefd=False) as f:
                chunk=f.read(131073)
            if b'\0' in chunk or len(chunk)>131072:
                raise ValueError('Open UTF-8 text files of up to 128 KiB here.')
            return {'content':chunk.decode(),'name':path.name,'path':str(path)}
        finally:
            os.close(fd)
    except (OSError,UnicodeError) as exc:
        raise ValueError('Unable to open this entry. Choose an existing UTF-8 file or directory without symlinks.') from exc


def tests(root):
    """Suggest commands from manifests without executing any repository code."""
    try:
        names={e['name'] for e in explore(root,Path('.'),True)['entries']}
    except ValueError:
        return []
    choices=[]
    if 'tests' in names or any(n.startswith('test_') and n.endswith('.py') for n in names):
        choices.append('python3 -B -m unittest discover'+(' -s tests' if 'tests' in names else ''))
    if 'pytest.ini' in names or 'conftest.py' in names or 'tests' in names:
        choices.append('python3 -B -m pytest')
    if 'package.json' in names:
        try:
            obj=json.loads(explore(root,Path('package.json'),False)['content'])
            if obj.get('scripts',{}).get('test'):
                choices.append('npm test')
        except (ValueError,AttributeError,RecursionError):
            pass
    for name,cmd in [('go.mod','go test ./...'),('Cargo.toml','cargo test'),('pom.xml','mvn test'),('gradlew','./gradlew test')]:
        if name in names:
            choices.append(cmd)
    if 'Makefile' in names:
        try:
            if any(line.startswith('test:') for line in explore(root,Path('Makefile'),False)['content'].splitlines()):
                choices.append('make test')
        except ValueError:
            pass
    return choices


_shells={}
_lock=threading.Lock()


class _Shell:
    """A plain text PTY with bounded scrollback. No HTML or terminal escapes executed."""
    def __init__(self,root,cid,epoch):
        self.scope=(root,cid,epoch)
        self.last=time.monotonic()
        master,slave=pty.openpty()
        try:
            fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',24,90,0,0))
            os.set_blocking(master,False)
            self.fd=master
            self.buffer=bytearray()
            env={k:os.environ[k] for k in ('HOME','USER','LANG','PATH') if k in os.environ}
            env.update(TERM='dumb',HISTFILE='/dev/null',PS1=r'\w $ ',PAGER='cat',GIT_TERMINAL_PROMPT='0')
            setup=('import fcntl,termios,os;fcntl.ioctl(0,termios.TIOCSCTTY,0);'
                   'os.execv("/bin/bash",["bash","--noprofile","--norc","-i"])')
            self.proc=subprocess.Popen([sys.executable,'-ISB','-c',setup],cwd=root,env=env,
                                       stdin=slave,stdout=slave,stderr=slave,start_new_session=True)
        except Exception:
            os.close(master)
            raise
        finally:
            os.close(slave)

    def close(self):
        if self.fd is None:
            return
        os.close(self.fd)
        self.fd=None
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()

    def pump(self,key):
        while self.fd is not None:
            try:
                ready=select.select([self.fd],[],[],.5)[0]
                revoked=self.scope[2]!=control.revision()
                with _lock:
                    if self.fd is None:
                        return
                    if time.monotonic()-self.last>120 or revoked:
                        _shells.pop(key,None)
                        self.close()
                        return
                    if ready:
                        chunk=os.read(self.fd,8192)
                        if not chunk:
                            self.close()
                            break
                        self.buffer.extend(chunk)
                        del self.buffer[:-65536]
            except (OSError,TypeError):
                with _lock:
                    self.close()
                break
        # Keep the last output until the UI polls once more.
        def remove():
            with _lock:
                _shells.pop(key,None)
        timer=threading.Timer(30,remove)
        timer.daemon=True
        timer.start()


def terminal(root,cid,epoch,data):
    if epoch!=control.revision():
        raise ValueError('Desktop access changed.')
    with _lock:
        key=data.get('session')
        if not key:
            if len(_shells)>=3:
                raise ValueError('Close another terminal first.')
            key=secrets.token_hex(24)
            task=_shells[key]=_Shell(root,cid,epoch)
            threading.Thread(target=task.pump,args=(key,),daemon=True).start()
            return {'session':key}
        task=_shells.get(key) if isinstance(key,str) else None
        if not task or task.scope!=(root,cid,epoch):
            raise ValueError('Terminal no longer available. Open a new terminal.')
        task.last=time.monotonic()
        if data.get('close'):
            _shells.pop(key)
            task.close()
            return {}
        text=data.get('text','')
        if not isinstance(text,str) or len(text.encode())>4096 or '\0' in text:
            raise ValueError('Send at most 4 KiB per terminal input.')
        if text and task.fd is not None:
            try:
                if os.write(task.fd,text.encode())!=len(text.encode()):
                    raise ValueError('Only part of this input was sent. Check the terminal.')
            except OSError as exc:
                raise ValueError('Terminal cannot currently accept input.') from exc
        result={'session':key,'output':task.buffer.decode(errors='replace'),'ended':task.fd is None}
        task.buffer.clear()
        if task.fd is None:
            _shells.pop(key)
        return result
