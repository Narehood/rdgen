"""The only jobs that contact the private generator are fetch and delivery."""

import io
import json
import os
from pathlib import Path
import re
import sys

from PIL import Image
import requests

from build_config import read_config, VERSION


def api(method, path, **kwargs):
    url = os.environ['GENURL'].rstrip('/') + path
    response = requests.request(method, url, headers={
        'Authorization': 'Bearer ' + os.environ['RDGEN_RUNNER_TOKEN'],
    }, timeout=180, allow_redirects=False, **kwargs)
    response.raise_for_status()
    if response.is_redirect:
        raise ValueError('The private generator must not redirect authenticated requests')
    return response


def fetch():
    if not os.environ.get('EXPECTED_RUSTDESK_SERVER') or not os.environ.get('EXPECTED_RUSTDESK_KEY'):
        raise ValueError('Configure the approved RustDesk server and public key in repository variables')
    # Inputs are data in environment variables, never interpolated Python.
    version = os.environ['SOURCE_VERSION']
    app_version = os.environ.get('APP_VERSION', '')
    if not VERSION.fullmatch(version) or (app_version and not VERSION.fullmatch(app_version)):
        raise ValueError('Signed builds require an explicit release version')
    location = json.loads(os.environ['ZIP_URL_JSON'])
    if location['url'].rstrip('/') != os.environ['GENURL'].rstrip('/'):
        raise ValueError('Configuration must come from the configured private generator')
    filename = location['file']
    if not re.fullmatch(r'secrets_[0-9a-f-]{36}\.zip', filename):
        raise ValueError('Invalid configuration filename')
    response = api('GET', '/get_zip', params={'filename': filename})
    Path('secrets.zip').write_bytes(response.content)
    config = read_config()
    if filename != f"secrets_{config['uuid']}.zip":
        raise ValueError('Configuration UUID does not match the requested build')
    output = Path('branding')
    output.mkdir(exist_ok=True)
    (output / 'README.txt').write_text('Validated build branding. No credentials.\n')
    for kind in ('icon', 'logo', 'privacy'):
        if config[f'{kind}link_url'] == 'false':
            continue
        if config[f'{kind}link_url'].rstrip('/') != os.environ['GENURL'].rstrip('/'):
            raise ValueError('Branding must come from the private generator')
        if (config[f'{kind}link_uuid'] != config['uuid']
                or config[f'{kind}link_file'] != f'{kind}.png'):
            raise ValueError('Unexpected branding path')
        data = api('GET', '/get_png', params={'uuid': config['uuid'], 'filename': f'{kind}.png'}).content
        if len(data) > 8 * 1024 * 1024:
            raise ValueError('Branding image exceeds 8 MiB')
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            image.convert('RGBA').save(output / f'{kind}.png')
    ref = requests.get(f'https://api.github.com/repos/rustdesk/rustdesk/git/ref/tags/{version}', timeout=30)
    ref.raise_for_status()
    target = ref.json()['object']
    if target['type'] == 'tag':
        tag = requests.get(target['url'], timeout=30)
        tag.raise_for_status()
        target = tag.json()['object']
    if target['type'] != 'commit' or not re.fullmatch(r'[0-9a-f]{40}', target['sha']):
        raise ValueError('Release tag does not point to a commit')
    with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
        output.write(f"uuid={config['uuid']}\nfilename={config['filename']}\nappname={config['appname']}\nsource_sha={target['sha']}\n")


def deliver():
    config = read_config()
    root = Path('downloads')
    files = sorted(p for p in root.rglob('*') if p.is_file())
    if not files:
        raise ValueError('No signed downloads were produced')
    names = set()
    for path in files:
        if path.name in names or not path.name.startswith(config['filename']):
            raise ValueError('Unexpected or duplicate download name')
        names.add(path.name)
        with path.open('rb') as source:
            api('POST', '/save_custom_client', data={'uuid': config['uuid']},
                files={'file': (path.name, source)})
    api('POST', '/updategh', json={'uuid': config['uuid'], 'status': 'success'})
    api('POST', '/cleanzip', json={'uuid': config['uuid']})


if __name__ == '__main__':
    {'fetch': fetch, 'deliver': deliver}[sys.argv[1]]()
