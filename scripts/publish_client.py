"""Publish collected CLIENT files; reject technician manifests before any upload."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import quote, urlsplit

import requests

from collect_builds import digest, SAFE_NAME, verify_checksums, verify_run, verify_source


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
                or not name.endswith(('.exe', '.msi', '.dmg', '.sha256', '.tar.gz', 'SHA256SUMS'))):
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


def publish(directory, config, upload=False):
    plan = publication_plan(directory, config)
    results = []
    for path, key in plan:
        url = config['public_base_url'].rstrip('/') + '/' + quote(key)
        if upload:
            if not os.environ.get('CLOUDFLARE_API_TOKEN'):
                raise ValueError('Set publication credentials through the environment')
            mime = ('application/gzip' if path.name.endswith('.tar.gz') else
                    'text/plain; charset=utf-8' if path.suffix == '.sha256' or path.name.endswith('SHA256SUMS') else
                    'application/x-apple-diskimage' if path.suffix == '.dmg' else
                    'application/octet-stream')
            command = ['node', config['wrangler_cli'], 'r2', 'object', 'put',
                       config['bucket'] + '/' + key, '--file', str(path), '--remote',
                       '--content-type', mime, '--cache-control', 'public, max-age=31536000, immutable']
            env = {**os.environ, 'CLOUDFLARE_ACCOUNT_ID': config['account_id'], 'WRANGLER_SEND_METRICS': 'false'}
            subprocess.run(command, env=env, check=True)
            response = requests.head(url, timeout=30, allow_redirects=False)
            response.raise_for_status()
            if response.status_code != 200 or response.headers.get('Content-Length') != str(path.stat().st_size):
                raise ValueError('The public download endpoint did not confirm the uploaded file')
        results.append({'file': path.name, 'key': key, 'url': url})
    if upload:
        (Path(directory) / 'published.json').write_text(json.dumps(results, indent=2) + '\n', encoding='utf-8')
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--config', type=Path, default=Path.home() / '.credentials/rdgen/publishing.json')
    parser.add_argument('--upload', action='store_true', help='Upload after validation; otherwise show the plan')
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding='utf-8'))
    print(json.dumps(publish(args.directory, config, args.upload), indent=2))
