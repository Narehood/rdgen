"""Maintained Qutzl client presets and shared branding, without credentials."""

import json
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile


BRANDING_DIRECTORY = Path(__file__).resolve().parent.parent / 'branding'


def preset_defaults(profile, platform=None):
    if profile not in ('public-support', 'technician'):
        raise ValueError('Unknown Qutzl client preset')
    data = json.loads((BRANDING_DIRECTORY / f'{profile}.json').read_text(encoding='utf-8'))
    if platform == 'macos':
        data['platform'] = 'macos'
        if profile == 'public-support':
            data['exename'] = 'qutzlsupport'
    elif platform == 'linux':
        if profile != 'public-support':
            raise ValueError('Linux builds are CLIENT-only')
        data['platform'] = 'linux'
        data['exename'] = 'qutzlsupport-linux'
    if settings.RUSTDESK_SERVER:
        data['serverIP'] = settings.RUSTDESK_SERVER
    if settings.RUSTDESK_PUBLIC_KEY:
        data['key'] = settings.RUSTDESK_PUBLIC_KEY
    return data


def public_defaults(platform=None):
    return preset_defaults('public-support', platform)


def default_branding():
    return ContentFile((BRANDING_DIRECTORY / 'qutzl-support.png').read_bytes(), name='qutzl-support.png')
