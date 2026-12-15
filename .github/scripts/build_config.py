"""Read only the documented build fields; never import arbitrary GITHUB_ENV keys."""

import base64
import json
import os
import re
import uuid

import pyzipper

FIELDS = set('build_profile server serverPort key apiServer custom uuid iconlink_url iconlink_uuid iconlink_file '
             'logolink_url logolink_uuid logolink_file privacylink_url privacylink_uuid '
             'privacylink_file appname genurl themeColor themeSurfaceLight themeSurfaceDark '
             'themeMeColor urlLink downloadLink delayFix rdgen xOffline removeNewVersionNotif '
             'update_public_key compname androidappid filename'.split())
VERSION = re.compile(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9][A-Za-z0-9.+-]*)?')


def read_config(path='secrets.zip'):
    password = os.environ['ZIP_PASSWORD']
    if not password:
        raise ValueError('ZIP_PASSWORD is required')
    with pyzipper.AESZipFile(path) as archive:
        archive.setpassword(password.encode())
        if archive.namelist() != ['secrets.json'] or archive.getinfo('secrets.json').file_size > 1024 * 1024:
            raise ValueError('Unexpected configuration archive')
        config = json.loads(archive.read('secrets.json'))
    validate_config(config)
    return config


def validate_config(config):
    if not isinstance(config, dict) or set(config) != FIELDS:
        raise ValueError('Unexpected configuration fields')
    for key, value in config.items():
        if not isinstance(value, str) or any(ord(c) < 32 for c in value):
            raise ValueError(f'Invalid value for {key}')
    profile = os.environ.get('EXPECTED_BUILD_PROFILE', 'public-support')
    if profile not in ('public-support', 'technician') or config['build_profile'] != profile:
        raise ValueError('Configuration does not match the selected client preset')
    for key in ('appname', 'compname', 'filename'):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}', config[key]):
            raise ValueError(f'Unsafe build name: {key}')
    for key in ('urlLink', 'downloadLink', 'apiServer', 'genurl', 'server', 'serverPort',
                'key', 'androidappid', 'update_public_key'):
        if re.search(r'''[&\\|'"$`;<>\s]''', config[key]):
            raise ValueError(f'Unsafe build value: {key}')
    uuid.UUID(config['uuid'])
    if len(base64.b64decode(config['key'], validate=True)) != 32:
        raise ValueError('Invalid RustDesk server public key')
    for key in ('themeColor', 'themeSurfaceLight', 'themeSurfaceDark', 'themeMeColor'):
        if config[key] and not re.fullmatch(r'#[0-9A-Fa-f]{6}', config[key]):
            raise ValueError(f'Invalid color: {key}')
    for key in ('rdgen', 'delayFix', 'xOffline', 'removeNewVersionNotif'):
        if config[key] not in ('true', 'false'):
            raise ValueError(f'Invalid boolean: {key}')
    if config['rdgen'] != 'true':
        raise ValueError('Only this private RDGen instance can supply builds')
    if config['removeNewVersionNotif'] != 'true' or config['update_public_key']:
        raise ValueError('Public support builds use manually distributed signed updates')
    for variable, field in (('EXPECTED_RUSTDESK_SERVER', 'server'), ('EXPECTED_RUSTDESK_KEY', 'key')):
        expected = os.environ.get(variable, '')
        if expected and config[field] != expected:
            raise ValueError(f'The build does not match the approved {field}')
    custom = json.loads(base64.b64decode(config['custom'], validate=True))
    if (not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]{0,79}', config['appname'])
            or custom.get('app-name') != config['appname']):
        raise ValueError('Embedded application identity must match the installer-safe build name')
    override = custom.get('override-settings', {})
    direction = 'incoming' if profile == 'public-support' else 'both'
    if (custom.get('conn-type', 'both') != direction or custom.get('password') or custom.get('salt')
            or override.get('approve-mode') != 'click'
            or override.get('direct-server') != 'N'
            or override.get('allow-hide-cm') != 'N'
            or override.get('allow-logon-screen-password') != 'N'
            or override.get('allow-auto-update') != 'N'
            or override.get('custom-rendezvous-server') != config['server'] + ':' + config['serverPort']
            or override.get('allow-remote-config-modification') != 'N'):
        raise ValueError('Client direction must match its preset and require click approval without a password')
    for values in (custom.get('default-settings', {}), override):
        if any(values.get(key) for key in ('password', 'salt', 'default-connect-password')):
            raise ValueError('Attended clients cannot contain saved passwords')


def export_config(config):
    with open(os.environ['GITHUB_ENV'], 'a', encoding='utf-8') as output:
        for key, value in config.items():
            if value:
                escaped = value.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
                print(f'::add-mask::{escaped}')
                output.write(f'{key}={value}\n')


if __name__ == '__main__':
    export_config(read_config(os.environ.get('ZIP_PATH', 'secrets.zip')))
