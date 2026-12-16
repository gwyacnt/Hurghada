#!/usr/bin/python3
"""User-optional boot marker. No network, command execution or shutdown privileges for the app."""
from pathlib import Path
import os
def is_lan(raw):
    # DMTF SMBIOS Type 1 system information, offset 18h, wake-up type 05h (LAN remote).
    return len(raw)>=25 and raw[0]==1 and raw[1]>=25 and raw[24]==5
def main():
    os.umask(0o022)
    root=Path('/run/local-ai-wake')
    root.mkdir(mode=0o755,exist_ok=True)
    if root.is_symlink() or root.stat().st_uid or root.stat().st_mode&0o022:raise SystemExit('Unsafe runtime directory.')
    marker=root/'boot-id'
    marker.unlink(missing_ok=True)
    source=Path('/sys/firmware/dmi/entries/1-0/raw')
    if source.is_file() and is_lan(source.read_bytes()):
        with marker.open('x') as out:out.write(Path('/proc/sys/kernel/random/boot_id').read_text())
if __name__=='__main__':main()
