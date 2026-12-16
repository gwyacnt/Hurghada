#!/usr/bin/python3
"""Check, remove or restore just the user-level desktop integration. User data is preserved."""
from pathlib import Path
import os,subprocess,sys,shutil,tempfile
os.umask(0o077)
ROOT=Path(__file__).resolve().parent
HOME=Path.home()
ITEMS={name:HOME/where/name for name,where in [
 ('org.localai.Workspace.desktop','.local/share/applications'),
 ('local-ai.service','.config/systemd/user'),('local-ai-engine.service','.config/systemd/user')]}
def same(src,dest):
    return not dest.is_symlink() and dest.is_file() and src.read_bytes()==dest.read_bytes()
def call(*cmd,check=True):
    return subprocess.run(cmd,check=check,timeout=80,cwd=ROOT)
def main():
    task=sys.argv[1] if len(sys.argv)==2 else 'check'
    if task not in ('check','remove','restore'):raise SystemExit('Use check, remove or restore.')
    found=[];conflicts=[]
    for name,p in ITEMS.items():
        src=ROOT/name
        if not src.is_file():raise SystemExit('Missing original integration file: '+name)
        match=same(src,p)
        if match: found.append(name)
        elif p.exists() or p.is_symlink():conflicts.append(name)
        print(name, 'installed' if match else 'different' if name in conflicts else 'absent')
    if task=='check':
        print('This check made no changes.')
        return
    if conflicts:raise SystemExit('Files differ from this installation. No changes were made.')
    if task=='remove':
        import workflows
        for row in workflows.list_workflows():
            if row['active']:workflows.disable(row['id'])
        if 'org.localai.Workspace.desktop' in found:
            check=subprocess.run(['gdbus','call','--session','--dest','org.freedesktop.DBus','--object-path','/org/freedesktop/DBus','--method','org.freedesktop.DBus.NameHasOwner','org.localai.Workspace'],capture_output=True,timeout=10)
            if b'true' in check.stdout:call('gapplication','action','org.localai.Workspace','quit')
        if 'local-ai.service' in found:call('systemctl','--user','disable','local-ai.service')
        for n in ('local-ai.service','local-ai-engine.service'):
            if n in found:call('systemctl','--user','stop',n)
        for n in found:
            if same(ROOT/n,ITEMS[n]):ITEMS[n].unlink()
    else:
        for name,p in ITEMS.items():
            if name in found:continue
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('xb') as dest:dest.write((ROOT/name).read_bytes())
    call('systemctl','--user','daemon-reload')
    if task=='restore' and (ROOT/'data/phone/pairing.json').is_file():call('systemctl','--user','enable','--now','local-ai.service')
    print('Desktop integration '+('removed' if task=='remove' else 'restored')+'. App files, models and conversations are unchanged.')
if __name__=='__main__':main()
