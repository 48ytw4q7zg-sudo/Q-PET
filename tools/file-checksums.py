"""Verify or update checksums of the files selected for this Git release."""
import argparse
import hashlib
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--write', action='store_true')
write = parser.parse_args().write
root = Path(__file__).resolve().parents[1]
raw = subprocess.check_output(['git', '-C', str(root), 'ls-files', '-z']).decode('utf-8')
files = [item for item in raw.split('\0') if item]
stage = subprocess.check_output(['git', '-C', str(root), 'ls-files', '--stage', '-z']).decode('utf-8')
modes = {}
for record in stage.split('\0'):
    if not record:
        continue
    head, _, name = record.partition('\t')
    modes[name] = head.split(' ', 1)[0]
entries = []
for name in files:
    target = root / name
    if modes.get(name) == '120000':
        data = target.read_bytes() if target.exists() else name.encode('utf-8')
    else:
        data = target.read_bytes()
    entries.append((hashlib.sha256(data).hexdigest(), name))
def render(items):
    return ''.join(f'{digest}  {name}\n' for digest, name in sorted(items, key=lambda x: x[1]) if name != 'SHA256SUMS.txt')
manifest = render(entries)
ledger = root / 'SHA256SUMS.txt'
if write:
    ledger.write_text(manifest, encoding='utf-8', newline='\n')
elif ledger.read_bytes() != manifest.encode('utf-8'):
    raise SystemExit('Resource checksums or file list differ.')
print(f'{manifest.count(chr(10))} resource checksums verified')