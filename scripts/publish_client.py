"""Publish collected CLIENT files; reject technician manifests before any upload."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import quote, urlsplit

import requests

from collect_builds import BINARY_SUFFIXES, digest, SAFE_NAME, verify_checksums, verify_run, verify_source


SITE_ALIASES = {
    'windows': {
        'qutzlsupport-win64.exe': 'qutzlsupport-win64.exe',
        'qutzlsupport-win64.msi': 'qutzlsupport-win64.msi',
        'windows-packaging-source.tar.gz': 'qutzlsupport-source-windows.tar.gz',
    },
    'macos': {
        'qutzlsupport-aarch64.dmg': 'qutzlsupport-macos-aarch64.dmg',
        'qutzlsupport-x86_64.dmg': 'qutzlsupport-macos-x86_64.dmg',
        'macos-source-aarch64.tar.gz': 'qutzlsupport-source-macos-aarch64.tar.gz',
        'macos-source-x86_64.tar.gz': 'qutzlsupport-source-macos-x86_64.tar.gz',
    },
    'linux': {
        'qutzlsupport-linux-x86_64.deb': 'qutzlsupport-linux-x86_64.deb',
        'qutzlsupport-linux-x86_64.rpm': 'qutzlsupport-linux-x86_64.rpm',
        'qutzlsupport-linux-suse-x86_64.rpm': 'qutzlsupport-linux-suse-x86_64.rpm',
        'qutzlsupport-linux-x86_64.AppImage': 'qutzlsupport-linux-x86_64.AppImage',
        'linux-packaging-source.tar.gz': 'qutzlsupport-source-linux-x86_64.tar.gz',
    },
}


def publication_plan(directory, config):
    directory = Path(directory).resolve()
    manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('profile') != 'public-support':
        raise ValueError('Technician files cannot be published')
    run, version = verify_run(manifest['run_id'], 'public-support', manifest['platform'])
    if run['head_sha'] != manifest.get('workflow_commit', manifest['rdgen_commit']) or version != manifest['version']:
        raise ValueError('Manifest does not match its successful public build')
    actual = {p.name for p in directory.iterdir()}
    expected = {item['name'] for item in manifest['files']}
    if actual - {'manifest.json', 'published.json'} != expected or len(expected) != len(manifest['files']):
        raise ValueError('Unexpected or duplicate files in the publication folder')
    verify_checksums(directory)
    normalized_version = re.sub(r'[^A-Za-z0-9.-]', '-', version)
    prefix = f'qutzlsupport-client-{normalized_version}-{manifest["platform"]}-r{manifest["run_id"]}-'
    plan = []
    for item in manifest['files']:
        name = item['name']
        if (not SAFE_NAME.fullmatch(name) or not name.startswith(prefix)
                or not name.endswith(tuple(BINARY_SUFFIXES) + ('.sha256', '.tar.gz', 'SHA256SUMS'))):
            raise ValueError('Unsafe publication filename')
        path = directory / name
        if path.is_symlink() or not path.is_file() or digest(path) != item['sha256'] or path.stat().st_size != item['size']:
            raise ValueError('A collected file changed after verification')
        if path.name.endswith('.tar.gz'):
            verify_source(path, 'public-support', manifest['rdgen_commit'])
        if path.stat().st_size > 300 * 1024 ** 2:
            raise ValueError('File exceeds the single-object uploader limit')
        key = name
        if not SAFE_NAME.fullmatch(key):
            raise ValueError('Publication key exceeds the download router limits')
        plan.append((path, key))
    if not any(path.name.endswith('.tar.gz') for path, _ in plan):
        raise ValueError('Public downloads must include corresponding source')
    base = urlsplit(config['public_base_url'])
    if base.scheme != 'https' or not base.netloc or base.query or base.fragment:
        raise ValueError('Configure an HTTPS download base URL')
    return plan


def site_alias_plan(directory, plan, staging):
    """Use validated CLIENT files without modifying signed bytes or their manifest."""
    manifest = json.loads((Path(directory) / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('profile') != 'public-support':
        raise ValueError('Technician files cannot be published')
    platform = manifest['platform']
    normalized_version = re.sub(r'[^A-Za-z0-9.-]', '-', manifest['version'])
    prefix = f'qutzlsupport-client-{normalized_version}-{platform}-r{manifest["run_id"]}-'
    files = dict((key, path) for path, key in plan)
    aliases = []
    for suffix, key in SITE_ALIASES[platform].items():
        path = files.get(prefix + suffix)
        if path is None:
            raise ValueError(f'Missing CLIENT package or corresponding source: {suffix}')
        aliases.append((path, key))
        checksum = Path(staging) / (key + '.sha256')
        checksum.write_text(f'{digest(path)}  {key}\n', encoding='utf-8')
        aliases.append((checksum, checksum.name))
    sums = Path(staging) / f'qutzlsupport-client-{platform}-SHA256SUMS'
    sums.write_text(''.join(f'{digest(path)}  {key}\n' for path, key in aliases), encoding='utf-8')
    aliases.append((sums, sums.name))
    return aliases


def upload_object(path, key, config, stable=False):
    mime = ('application/gzip' if key.endswith('.tar.gz') else
            'text/plain; charset=utf-8' if key.endswith(('.sha256', 'SHA256SUMS')) else
            'application/x-apple-diskimage' if key.endswith('.dmg') else 'application/octet-stream')
    cache = 'public, max-age=0, must-revalidate' if stable else 'public, max-age=31536000, immutable'
    command = ['node', config['wrangler_cli'], 'r2', 'object', 'put',
               config['bucket'] + '/' + key, '--file', str(path), '--remote',
               '--content-type', mime, '--cache-control', cache]
    # Wrangler supports its existing OAuth login or an environment API token.
    env = {**os.environ, 'CLOUDFLARE_ACCOUNT_ID': config['account_id'], 'WRANGLER_SEND_METRICS': 'false'}
    subprocess.run(command, env=env, check=True)
    url = config['public_base_url'].rstrip('/') + '/' + quote(key)
    response = requests.head(url, timeout=30, allow_redirects=False,
                             headers={'Accept-Encoding': 'identity', 'Cache-Control': 'no-cache'})
    response.raise_for_status()
    with path.open('rb') as source:
        expected_etag = hashlib.file_digest(source, 'md5').hexdigest()
    if (response.status_code != 200 or response.headers.get('Content-Length') != str(path.stat().st_size)
            or response.headers.get('ETag', '').strip('"') != expected_etag):
        raise ValueError('The public download endpoint did not confirm the uploaded bytes')


def publish(directory, config, upload=False, *, site_aliases=False):
    plan = publication_plan(directory, config)
    results = []
    with tempfile.TemporaryDirectory(prefix='qutzl-client-publish-') as staging:
        aliases = site_alias_plan(directory, plan, staging) if site_aliases else []
        stable_keys = {key for _, key in aliases}
        # Validate every alias before uploading anything; upload versioned files first.
        for path, key in plan + aliases:
            if upload:
                upload_object(path, key, config, stable=key in stable_keys)
            results.append({'file': path.name, 'key': key,
                            'url': config['public_base_url'].rstrip('/') + '/' + quote(key),
                            'sha256': digest(path)})
    if upload:
        (Path(directory) / 'published.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--config', type=Path, default=Path.home() / '.credentials/rdgen/publishing.json')
    parser.add_argument('--upload', action='store_true', help='Upload after validation; otherwise show the plan')
    parser.add_argument('--site-aliases', action='store_true', help='Also refresh the site download names and matching checksums')
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    print(json.dumps(publish(args.directory, config, args.upload, site_aliases=args.site_aliases), indent=2))
