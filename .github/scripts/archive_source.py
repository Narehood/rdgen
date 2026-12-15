"""Keep the patched source used by packaging and record both source revisions."""
import json
import os
from pathlib import Path
import tarfile

excluded = {'ephemeral', '.plugin_symlinks', 'output', 'signed', 'unsigned', '.git', '.dart_tool', '.venv', 'target', 'vcpkg', 'rdgen-tools',
            'rustdesk', 'secrets.zip', 'packaging-source.tar.gz', 'node_modules', 'installed',
            'windows-x64-release.zip', 'usbmmidd_v2.zip', 'rustdesk_printer_driver_v4-1.4.zip'}


def include(info):
    parts = Path(info.name).parts
    if any(part in excluded for part in parts) or 'build' in parts:
        return None
    return info


Path('rdgen-build.json').write_text(json.dumps({
    'rustdesk_commit': os.environ['SOURCE_SHA'],
    'rdgen_commit': os.environ['GITHUB_SHA'],
    'profile': os.environ.get('BUILD_PROFILE', 'public-support'),
}, indent=2) + '\n')
with tarfile.open('packaging-source.tar.gz', 'w:gz') as archive:
    archive.add('.', arcname='.', filter=include)
