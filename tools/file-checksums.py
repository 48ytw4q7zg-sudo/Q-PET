"""Verify or update checksums of the files selected for this Git release."""
import argparse
import hashlib
from pathlib import Path
import subprocess

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--write',action='store_true')
write=parser.parse_args().write
root=Path(__file__).resolve().parents[1]
files=subprocess.check_output(['git','-C',str(root),'ls-files','-z']).decode('utf-8').split('\0')
def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
manifest=''.join(f'{digest(root/name)}  {name}\n' for name in sorted(files) if name and name!='SHA256SUMS.txt')
ledger=root/'SHA256SUMS.txt'
if write:ledger.write_text(manifest,encoding='utf-8',newline='\n')
elif ledger.read_bytes()!=manifest.encode('utf-8'):raise SystemExit('Resource checksums or file list differ.')
print(f'{manifest.count(chr(10))} resource checksums verified')
