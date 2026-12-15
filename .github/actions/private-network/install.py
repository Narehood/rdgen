"""Install one pinned official release, checking its published artifact digest."""
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
import urllib.request

VERSION = '0.85.0'
EXPECTED_SHA256 = 'e061e51d3be75af429da4be5c09b969996b60ae9f0aff79546302001becd5197'
url = f'https://github.com/netbirdio/netbird/releases/download/v{VERSION}/netbird_{VERSION}_linux_amd64.tar.gz'
with urllib.request.urlopen(url, timeout=120) as response:
    data = response.read()
if hashlib.sha256(data).hexdigest() != EXPECTED_SHA256:
    raise ValueError('NetBird artifact checksum mismatch')
with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as archive:
    member = next(m for m in archive.getmembers() if m.name in ('netbird', './netbird'))
    if not member.isfile():
        raise ValueError('Expected a regular netbird binary')
    destination = Path('netbird')
    destination.write_bytes(archive.extractfile(member).read())
subprocess.run(['sudo', 'install', '-m', '0755', str(destination), '/usr/local/bin/netbird'], check=True)
