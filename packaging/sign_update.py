#!/usr/bin/python3
"""Sign a clean committed source tree for an app-only release.

Run from the target checkout, before committing the detached signature, with
--base pointing to the exact previous release. Never generates or exports keys.
"""
import argparse
import importlib.util
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('signed_updates', ROOT / 'app/signed_updates.py')
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


def version(root):
    data = (root / 'app/updates.py').read_text('utf-8')
    tags = re.findall(r"""^VERSION\s*=\s*['"](v[0-9.]+)['"]\s*$""", data, re.M)
    if len(tags) != 1 or not policy._TAG.fullmatch(tags[0]):
        raise ValueError('Expected one semantic VERSION in app/updates.py.')
    return tags[0]


def sign(base, root, paths, key):
    """Return canonical signed bytes. No files are written by this function."""
    old, tag = version(base), version(root)
    if tuple(map(int, tag[1:].split('.'))) <= tuple(map(int, old[1:].split('.'))):
        raise ValueError('Bump the application version before signing.')
    manifest = set((root / 'packaging/manifest.txt').read_text('utf-8').splitlines())
    paths = set(paths) - {policy.SIGNATURE}
    if {n for n in paths if n.startswith('app/')} != {'app/' + n for n in manifest}:
        raise ValueError('The tracked application files must match the manifest.')
    files, before = {}, {}
    for name in sorted(paths):
        path = root / name
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError('Only regular files can be signed.')
        files[name] = policy.digest(path.read_bytes())
        if name.startswith('app/') and policy._CODE.fullmatch(name[4:]):
            before[name[4:]] = policy.digest((base / name).read_bytes())
            if name[4:] not in policy._FIXED:
                continue
        if name == 'setup' or name.startswith(('app/', 'packaging/')):
            if (base / name).read_bytes() != path.read_bytes():
                raise ValueError(f'{name} requires a full ./setup release.')
    payload = dict(format=policy._FORMAT, base=old, version=tag, files=files, before=before)
    signed = policy.canonical(dict(payload=payload, signature=key.sign(policy.canonical(payload)).hex()))
    policy._proof(signed, key.public_key())
    return signed + b'\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--key', required=True, type=Path, help='Private Ed25519 PEM stored outside both checkouts')
    args = parser.parse_args()
    base = args.base.resolve()
    target = ROOT / policy.SIGNATURE
    key_path = args.key
    st = key_path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077
            or any(key_path.resolve().is_relative_to(p) for p in (ROOT, base))):
        parser.error('Use a private key you own with mode 0600, outside the repositories.')
    git = ['git', '-C', str(ROOT)]
    subprocess.run(git + ['diff', '--quiet', 'HEAD', '--', '.', ':!' + policy.SIGNATURE], check=True)
    names = subprocess.check_output(git + ['ls-files', '-z']).decode().split('\0')
    key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        parser.error('Expected an Ed25519 private key.')
    content = sign(base, ROOT, filter(None, names), key)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        out.write(content)
    os.replace(out.name, target)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    print(f'Publisher SHA-256 {policy.digest(public)}')
    print(f'Signed {version(ROOT)}. Commit only {policy.SIGNATURE} and publish the exact signed tree.')


if __name__ == '__main__':
    main()
