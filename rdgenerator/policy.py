"""Validate build inputs before they reach shell-based upstream workflows."""

import base64
import binascii
import re

from django.conf import settings


SAFE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9 ._-]{0,79}')
SAFE_VERSION = re.compile(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9][A-Za-z0-9.+-]*)?')
SAFE_ADDRESS = re.compile(r'[A-Za-z0-9.:[\]-]+')
SAFE_URL = re.compile(r'https?://[A-Za-z0-9.:[\]/%_~+=?#-]+')
SIGNED_PROFILES = ('public-support', 'technician')


def validate_build_input(params):
    errors = {}
    source_version = params.get('version', '')
    if source_version and (not isinstance(source_version, str) or not (
        source_version == 'master' or SAFE_VERSION.fullmatch(source_version)
    )):
        errors['version'] = 'Use a release version or master.'
    if source_version == 'master' and settings.RDGEN_BUILD_PROFILE in SIGNED_PROFILES:
        errors['version'] = 'Public signed builds require an explicit RustDesk release version.'
    for field in ('appname', 'compname', 'exename'):
        value = params.get(field, '')
        if not isinstance(value, str) or (value and not SAFE_NAME.fullmatch(value)):
            errors[field] = 'Use up to 80 letters, numbers, spaces, dots, underscores or hyphens.'
    for field in ('serverIP', 'serverPort', 'key', 'apiServer', 'urlLink', 'downloadLink',
                  'app_version', 'defaultManual', 'overrideManual', 'permanentPassword',
                  'update_public_key', 'androidappid', 'sh_secret_field'):
        value = params.get(field, '')
        if not isinstance(value, str) or '\x00' in value or len(value) > 65536:
            errors[field] = 'Must be a string without null bytes, up to 65536 characters.'
    for field in ('serverIP', 'serverPort', 'key', 'apiServer', 'urlLink', 'downloadLink',
                  'app_version', 'update_public_key', 'androidappid'):
        value = params.get(field, '')
        if isinstance(value, str) and re.search(r'''[&\\|'"$`;<>\s]''', value):
            errors[field] = 'Contains characters unsupported by the build scripts.'
    for field in ('urlLink', 'downloadLink', 'apiServer'):
        value = params.get(field, '')
        if value and isinstance(value, str) and not (
            SAFE_URL.fullmatch(value) or (field == 'apiServer' and SAFE_ADDRESS.fullmatch(value))
        ):
            errors[field] = 'Use an HTTP(S) URL (or host:port for the API server).'
    server = params.get('serverIP', '')
    if server and isinstance(server, str) and not SAFE_ADDRESS.fullmatch(server):
        errors['serverIP'] = 'Use a hostname or IP address.'
    port = params.get('serverPort', '')
    if port and (not isinstance(port, str) or not port.isascii() or not port.isdigit()
                 or not 1 <= int(port) <= 65535):
        errors['serverPort'] = 'Use a port between 1 and 65535.'
    version = params.get('app_version', '')
    if version and isinstance(version, str) and not SAFE_VERSION.fullmatch(version):
        errors['app_version'] = 'Use a semantic version such as 1.5.4+1.'
    key = params.get('key') or settings.RUSTDESK_PUBLIC_KEY
    if key and isinstance(key, str):
        try:
            if len(base64.b64decode(key, validate=True)) != 32:
                raise ValueError
        except (binascii.Error, ValueError):
            errors['key'] = 'Use the 32-byte base64 public key from id_ed25519.pub.'
    if params.get('platform', 'windows') not in settings.RDGEN_ALLOWED_PLATFORMS:
        errors['platform'] = 'This platform is disabled on this builder.'
    platform = params.get('platform', 'windows')
    if settings.RDGEN_BUILD_PROFILE in SIGNED_PROFILES and platform not in ('windows', 'macos', 'linux'):
        errors['platform'] = 'The maintained client flow supports Windows, macOS and Linux.'
    if settings.RDGEN_BUILD_PROFILE == 'technician' and platform == 'linux':
        errors['platform'] = 'Linux builds are CLIENT-only.'
    return errors


def enforce_public_support_policy(custom):
    """Apply attended-only policy after manual settings for both signed presets."""
    if settings.RDGEN_BUILD_PROFILE not in SIGNED_PROFILES:
        return
    if settings.RDGEN_BUILD_PROFILE == 'public-support':
        custom['conn-type'] = 'incoming'
    else:
        custom.pop('conn-type', None)  # Upstream's default enables both directions.
    custom.pop('password', None)
    custom.pop('salt', None)
    override = custom['override-settings']
    override.update({
        'approve-mode': 'click',
        'verification-method': 'use-temporary-password',
        'allow-hide-cm': 'N',
        'direct-server': 'N',
        'allow-remote-config-modification': 'N',
        'hide-tray': 'N',
        'hide-cm': 'N',
        'allow-logon-screen-password': 'N',
        'enable-trusted-devices': 'N',
        'allow-remote-cm-modification': 'N',
        'hide-stop-service': 'N',
        'allow-auto-update': 'N',
    })
    # A default password is unnecessary for attended support and could be
    # extracted from a public client even if it only initiated connections.
    for values in (custom['default-settings'], override):
        for key in ('password', 'salt', 'default-connect-password'):
            values.pop(key, None)
