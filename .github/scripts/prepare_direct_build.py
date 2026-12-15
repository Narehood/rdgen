"""Prepare maintained client presets locally on the build runner, without a service."""

import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sys
import tempfile

import requests

from build_config import read_config, VERSION

ROOT = Path(__file__).resolve().parents[2]


def release_commit(version):
    headers = {'Accept': 'application/vnd.github+json'}
    if os.environ.get('GITHUB_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GITHUB_TOKEN']
    response = requests.get(
        f'https://api.github.com/repos/rustdesk/rustdesk/git/ref/tags/{version}', headers=headers, timeout=30)
    response.raise_for_status()
    target = response.json()['object']
    if target['type'] == 'tag':
        if not re.fullmatch(r'[0-9a-f]{40}', target['sha']):
            raise ValueError('Invalid annotated tag')
        response = requests.get(
            'https://api.github.com/repos/rustdesk/rustdesk/git/tags/' + target['sha'], headers=headers, timeout=30)
        response.raise_for_status()
        target = response.json()['object']
    if target['type'] != 'commit' or not re.fullmatch(r'[0-9a-f]{40}', target['sha']):
        raise ValueError('Release tag must resolve to a commit')
    return target['sha']


def prepare(output_directory):
    profile = os.environ['BUILD_PROFILE']
    platform = os.environ['BUILD_PLATFORM']
    version = os.environ['SOURCE_VERSION']
    app_version = os.environ.get('APP_VERSION', '')
    if profile not in ('public-support', 'technician') or platform not in ('windows', 'macos', 'linux'):
        raise ValueError('Unknown signed client preset or platform')
    if platform == 'linux' and profile != 'public-support':
        raise ValueError('Linux builds are CLIENT-only')
    if not VERSION.fullmatch(version) or (app_version and not VERSION.fullmatch(app_version)):
        raise ValueError('Choose an explicit release and a valid application version')
    for variable in ('ZIP_PASSWORD', 'EXPECTED_RUSTDESK_SERVER', 'EXPECTED_RUSTDESK_KEY'):
        if not os.environ.get(variable):
            raise ValueError(f'{variable} must be configured')
    os.environ.update(DJANGO_SETTINGS_MODULE='rdgen.settings',
                      RDGEN_ALLOWED_PLATFORMS='windows,macos,linux',
                      RDGEN_BUILD_PROFILE=profile, EXPECTED_BUILD_PROFILE=profile,
                      RUSTDESK_SERVER=os.environ['EXPECTED_RUSTDESK_SERVER'],
                      RUSTDESK_PUBLIC_KEY=os.environ['EXPECTED_RUSTDESK_KEY'])
    os.environ.setdefault('SECRET_KEY', secrets.token_urlsafe(48))
    sys.path.insert(0, str(ROOT))
    import django
    django.setup()
    from rdgenerator.views import generate_custom_client

    destination = Path(output_directory).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    previous = Path.cwd()
    with tempfile.TemporaryDirectory() as temporary:
        try:
            os.chdir(temporary)
            result = generate_custom_client(
                {'platform': platform, 'version': version, 'app_version': app_version},
                'https://build.invalid', dispatch=False)
            if not result['success']:
                raise ValueError(result['error'])
            config = read_config(result['zip_path'])
            shutil.copyfile(result['zip_path'], destination / 'secrets.zip')
            branding = destination / 'build-branding'
            branding.mkdir(exist_ok=True)
            for kind in ('icon', 'logo'):
                shutil.copyfile(Path('png') / result['uuid'] / f'{kind}.png', branding / f'{kind}.png')
        finally:
            os.chdir(previous)
    return {'source_sha': release_commit(version), 'filename': config['filename'],
            'appname': config['appname'], 'profile': profile}


if __name__ == '__main__':
    outputs = prepare(os.environ.get('BUILD_OUTPUT_DIRECTORY', '.'))
    with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as target:
        for key, value in outputs.items():
            target.write(f'{key}={value}\n')
    print('Prepared validated client preset and shared blue Qutzl branding.')
