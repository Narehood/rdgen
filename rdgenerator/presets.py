"""Public client defaults and branding, without technician credentials."""

import json
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile


BRANDING_DIRECTORY = Path(__file__).resolve().parent.parent / 'branding'


def public_defaults(platform=None):
    data = json.loads((BRANDING_DIRECTORY / 'public-support.json').read_text(encoding='utf-8'))
    if platform == 'macos':
        data['platform'] = 'macos'
        data['exename'] = 'qutzlsupport'
    if settings.RUSTDESK_SERVER:
        data['serverIP'] = settings.RUSTDESK_SERVER
    if settings.RUSTDESK_PUBLIC_KEY:
        data['key'] = settings.RUSTDESK_PUBLIC_KEY
    return data


def default_branding():
    return ContentFile((BRANDING_DIRECTORY / 'qutzl-support.png').read_bytes(), name='qutzl-support.png')
