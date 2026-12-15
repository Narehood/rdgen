"""Use a friendly Windows label without changing executable/service identities."""

from pathlib import Path
import re

DISPLAY_NAME = 'Qutzl Support'


def patch_metadata(root):
    root = Path(root)
    for relative in ('Cargo.toml', 'libs/portable/Cargo.toml'):
        path = root / relative
        source = path.read_text(encoding='utf-8')
        for field in ('ProductName', 'FileDescription'):
            source, count = re.subn(rf'(?m)^{field}\s*=\s*"[^"\n]*"',
                                    f'{field} = "{DISPLAY_NAME}"', source)
            if count != 1:
                raise ValueError(f'Expected one {field} resource in {relative}')
        path.write_text(source, encoding='utf-8')
    path = root / 'flutter/windows/runner/Runner.rc'
    source = path.read_text(encoding='utf-8')
    for field in ('ProductName', 'FileDescription'):
        source, count = re.subn(rf'(VALUE "{field}",\s*)"[^"\n]*"',
                                rf'\g<1>"{DISPLAY_NAME}"', source)
        if count != 1:
            raise ValueError(f'Expected one {field} resource in Runner.rc')
    path.write_text(source, encoding='utf-8')


if __name__ == '__main__':
    patch_metadata('.')
