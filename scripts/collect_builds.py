"""Collect successful signed client runs into Downloads; keep technician files local."""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'Narehood/rdgen'
SAFE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,254}')
VERSION = re.compile(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9][A-Za-z0-9.+-]*)?')
BINARY_SUFFIXES = {'.exe', '.msi', '.dmg', '.deb', '.rpm', '.AppImage'}


def gh(*arguments):
    return subprocess.run(['gh', *arguments], check=True, capture_output=True,
                          text=True, encoding='utf-8').stdout


def digest(path):
    with Path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def downloads_directory():
    if os.name == 'nt':
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
            value, _ = winreg.QueryValueEx(key, '{374DE290-123F-4565-9164-39C4925E467B}')
            return Path(os.path.expandvars(value))
    return Path.home() / 'Downloads'


def verify_run(run_id, profile, platform, *, preview_commit=None):
    run = json.loads(gh('api', f'repos/{REPOSITORY}/actions/runs/{run_id}'))
    title = run['display_title'].split(' | ')
    preview = (profile in ('technician', 'public-support') and platform in ('windows', 'macos', 'linux')
               and (platform != 'linux' or profile == 'public-support')
               and isinstance(preview_commit, str) and re.fullmatch(r'[0-9a-f]{40}', preview_commit)
               and run['head_branch'] == 'security/private-signed-builder'
               and run['head_sha'] == preview_commit)
    if (run['conclusion'] != 'success' or (run['head_branch'] != 'master' and not preview)
            or run['event'] != 'workflow_dispatch'
            or run['path'] != f'.github/workflows/generator-{platform}.yml'
            or run['repository']['full_name'] != REPOSITORY
            or len(title) != 4 or title[:3] != ['Qutzl Support', platform, profile]
            or not VERSION.fullmatch(title[3])):
        raise ValueError('Run provenance, result or client preset does not match')
    return run, title[3]


def verify_checksums(directory):
    binaries = [p for p in Path(directory).iterdir() if p.suffix in BINARY_SUFFIXES]
    if not binaries:
        raise ValueError('No signed client downloads found')
    for path in binaries:
        checksum = path.with_name(path.name + '.sha256')
        parts = checksum.read_text(encoding='utf-8-sig').strip().split()
        if (len(parts) != 2 or parts[1].lstrip('*') != path.name
                or parts[0].lower() != digest(path)):
            raise ValueError(f'Checksum mismatch for {path.name}')


def verify_source(path, profile, commit):
    with tarfile.open(path) as archive:
        members = [m for m in archive.getmembers() if m.name in ('rdgen-build.json', './rdgen-build.json')]
        if len(members) != 1 or not members[0].isfile() or members[0].size > 4096:
            raise ValueError('Source revision metadata is missing or invalid')
        data = json.load(archive.extractfile(members[0]))
    if data.get('profile') != profile or data.get('rdgen_commit') != commit:
        raise ValueError('Source archive does not match the workflow and client preset')
    if not re.fullmatch(r'[0-9a-f]{40}', data.get('rustdesk_commit', '')):
        raise ValueError('Source archive has no pinned RustDesk revision')
    return data['rustdesk_commit']


def collect(run_id, profile, platform, output_root=None, *, preview_commit=None, build_commit=None):
    run, version = verify_run(run_id, profile, platform, preview_commit=preview_commit)
    source_commit = build_commit or run['head_sha']
    if not re.fullmatch(r'[0-9a-f]{40}', source_commit):
        raise ValueError('Specify the exact source build commit')
    parent = Path(output_root or downloads_directory() / 'Qutzl Support').resolve()
    parent.mkdir(parents=True, exist_ok=True)
    category = 'Technician' if profile == 'technician' else 'Public'
    destination = parent / category / version / platform / str(run_id)
    if destination.exists():
        raise ValueError('This run has already been collected; existing downloads were preserved')
    spec = importlib.util.spec_from_file_location('artifact_crypto', ROOT / '.github/scripts/artifact_crypto.py')
    crypto = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(crypto)
    if profile == 'technician' and not os.environ.get('PRIVATE_ARTIFACT_PASSWORD'):
        key = Path.home() / '.credentials/rdgen/artifact-password.txt'
        os.environ['PRIVATE_ARTIFACT_PASSWORD'] = key.read_text(encoding='utf-8').strip()
    finals = {'windows': ['client-signed-windows'],
              'macos': ['client-signed-macos-x86_64', 'client-signed-macos-aarch64'],
              'linux': ['client-built-linux-x86_64']}[platform]
    sources = {'windows': ['windows-packaging-source'],
               'macos': ['macos-source-x86_64', 'macos-source-aarch64'],
               'linux': ['linux-packaging-source']}[platform]
    with tempfile.TemporaryDirectory(prefix='rdgen-collect-', dir=parent) as temporary:
        temporary = Path(temporary).resolve()
        assert temporary.parent == parent
        ready = temporary / 'ready'
        ready.mkdir()
        source_revisions = set()
        for name in finals + sources:
            downloaded = temporary / name
            gh('run', 'download', str(run_id), '--repo', REPOSITORY, '--name', name, '--dir', str(downloaded))
            if profile == 'technician':
                if sorted(p.name for p in downloaded.iterdir()) != ['secured.zip']:
                    raise ValueError('Technician artifacts must be encrypted')
                restored = temporary / (name + '-decrypted')
                crypto.unpack(downloaded / 'secured.zip', restored)
            else:
                restored = downloaded
            for path in restored.iterdir():
                if path.is_symlink() or not path.is_file() or not SAFE_NAME.fullmatch(path.name):
                    raise ValueError('Unexpected download path')
                if name in sources:
                    if path.name != 'packaging-source.tar.gz':
                        raise ValueError('Unexpected source archive')
                    source_revisions.add(verify_source(path, profile, source_commit))
                    filename = name + '.tar.gz'
                else:
                    if path.suffix not in BINARY_SUFFIXES | {'.sha256'}:
                        raise ValueError('Unexpected signed download type')
                    filename = path.name
                if (ready / filename).exists():
                    raise ValueError('Duplicate download names')
                shutil.copyfile(path, ready / filename)
        verify_checksums(ready)
        extensions = {p.suffix for p in ready.iterdir()}
        if (len(source_revisions) != 1
                or (platform == 'windows' and not {'.exe', '.msi'} <= extensions)
                or (platform == 'linux' and not {'.deb', '.AppImage'} <= extensions)
                or (platform == 'macos' and len(list(ready.glob('*.dmg'))) != 2)):
            raise ValueError('The client build is incomplete')
        if platform == 'windows' and os.name == 'nt':
            subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-File',
                            str(ROOT / '.github/scripts/verify-windows.ps1'),
                            '-Directory', str(ready)], check=True)
        # Use flat versioned names locally and publicly so checksums reference
        # exactly the filenames returned by the download endpoint.
        normalized_version = re.sub(r'[^A-Za-z0-9.-]', '-', version)
        role = 'client' if profile == 'public-support' else 'technician'
        prefix = f'qutzlsupport-{role}-{normalized_version}-{platform}-r{run_id}-'
        named = temporary / 'versioned'
        named.mkdir()
        for path in sorted(ready.iterdir()):
            if path.suffix == '.sha256':
                continue
            filename = prefix + path.name
            if not SAFE_NAME.fullmatch(filename):
                raise ValueError('Versioned filename is too long')
            shutil.copyfile(path, named / filename)
        for path in list(named.iterdir()):
            if path.suffix in BINARY_SUFFIXES:
                path.with_name(path.name + '.sha256').write_text(
                    f'{digest(path)}  {path.name}\n', encoding='utf-8')
        ready = named
        sums = ''.join(f'{digest(p)}  {p.name}\n' for p in sorted(ready.iterdir()))
        (ready / (prefix + 'SHA256SUMS')).write_text(sums, encoding='utf-8')
        files = [{'name': p.name, 'sha256': digest(p), 'size': p.stat().st_size}
                 for p in sorted(ready.iterdir())]
        manifest = {'profile': profile, 'platform': platform, 'version': version,
                    'run_id': run_id, 'run_url': run['html_url'], 'rdgen_commit': source_commit,
                    'workflow_commit': run['head_sha'],
                    'branch': run['head_branch'],
                    'rustdesk_commit': source_revisions.pop(), 'files': files}
        (ready / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ready, destination)
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=int)
    parser.add_argument('--profile', required=True, choices=('public-support', 'technician'))
    parser.add_argument('--platform', required=True, choices=('windows', 'macos', 'linux'))
    parser.add_argument('--output-root', type=Path)
    parser.add_argument('--expected-preview-commit', help='Exact reviewed commit for a pre-release build')
    parser.add_argument('--expected-build-commit', help='Original source commit when reusing a signed payload')
    args = parser.parse_args()
    print(collect(args.run, args.profile, args.platform, args.output_root,
                  preview_commit=args.expected_preview_commit, build_commit=args.expected_build_commit))
