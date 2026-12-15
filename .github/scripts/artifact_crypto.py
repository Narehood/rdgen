"""Keep technician build artifacts encrypted while stored by the CI service."""

import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import sys
import tempfile

import pyzipper

PROFILES = ('public-support', 'technician')
MAX_SIZE = 8 * 1024 ** 3


def profile():
    value = os.environ['ARTIFACT_PROFILE']
    if value not in PROFILES:
        raise ValueError('Unknown artifact preset')
    return value


def password():
    value = os.environ.get('PRIVATE_ARTIFACT_PASSWORD', '')
    if len(value) < 32:
        raise ValueError('A strong technician artifact password is required')
    return value.encode('utf-8')


def safe_target(root, name):
    relative = PurePosixPath(name)
    if (not name or '\\' in name or ':' in name or relative.is_absolute()
            or any(part in ('..', '.') for part in name.split('/'))):
        raise ValueError('Unsafe archive path')
    target = root.joinpath(*relative.parts)
    if not target.resolve().is_relative_to(root.resolve()) or target.is_symlink():
        raise ValueError('Archive path escapes its destination')
    return target


def files_in(path):
    if path.is_symlink():
        raise ValueError('Links are not allowed in build artifacts')
    if path.is_file():
        return [(path, path.name)]
    files = []
    for item in sorted(path.rglob('*')):
        if item.is_symlink():
            raise ValueError('Links are not allowed in build artifacts')
        if item.is_file():
            files.append((item, item.relative_to(path).as_posix()))
    if not files:
        raise ValueError('No artifact files found')
    return files


def pack(source, destination):
    items = files_in(Path(source))
    with pyzipper.AESZipFile(destination, 'w', compression=pyzipper.ZIP_DEFLATED,
                            encryption=pyzipper.WZ_AES) as archive:
        archive.setpassword(password())
        archive.setencryption(pyzipper.WZ_AES, nbits=256)
        for path, name in items:
            archive.write(path, name)


def unpack(source, destination):
    root = Path(destination).resolve()
    root.mkdir(parents=True, exist_ok=True)
    with pyzipper.AESZipFile(source) as archive:
        archive.setpassword(password())
        members = archive.infolist()
        if len(members) > 100000 or sum(item.file_size for item in members) > MAX_SIZE:
            raise ValueError('Artifact archive exceeds its limits')
        seen = set()
        for item in members:
            name = item.filename.rstrip('/')
            target = safe_target(root, name)
            mode = item.external_attr >> 16
            if stat.S_ISLNK(mode) or name.casefold() in seen:
                raise ValueError('Links and duplicate paths are not allowed')
            seen.add(name.casefold())
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if not item.flag_bits & 1 or item.wz_aes_strength != 3:
                raise ValueError('Technician files must use AES-256 encryption')
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as source_file, target.open('xb') as output:
                shutil.copyfileobj(source_file, output)


def write_output(key, value):
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
        output.write(f'{key}={value}\n')


def stage_upload():
    if profile() == 'public-support':
        files_in(Path(os.environ['ARTIFACT_PATH']))
        write_output('path', os.environ['ARTIFACT_PATH'])
    else:
        location = Path(tempfile.mkdtemp(prefix='rdgen-protected-', dir=os.environ['RUNNER_TEMP'])) / 'secured.zip'
        pack(os.environ['ARTIFACT_PATH'], location)
        write_output('path', location)


def stage_download():
    profile()
    location = tempfile.mkdtemp(prefix='rdgen-download-', dir=os.environ['RUNNER_TEMP'])
    write_output('path', location)


def receive():
    source = Path(os.environ['ARTIFACT_SOURCE'])
    destination = Path(os.environ['ARTIFACT_PATH']).resolve()
    if profile() == 'technician':
        if sorted(p.name for p in source.iterdir()) != ['secured.zip']:
            raise ValueError('Expected an encrypted technician artifact')
        unpack(source / 'secured.zip', destination)
    else:
        for path, name in files_in(source):
            target = safe_target(destination, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with path.open('rb') as source_file, target.open('xb') as output:
                shutil.copyfileobj(source_file, output)


if __name__ == '__main__':
    {'upload': stage_upload, 'download': stage_download, 'receive': receive}[sys.argv[1]]()
