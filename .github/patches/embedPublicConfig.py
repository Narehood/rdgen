"""Compile the attended-support policy into the signed executable.

Public builds never load unsigned configuration from custom.txt/custom_.txt.
The vendor custom-client signature check is replaced only for a constant that
we validate and embed in the binary before native signing.
"""

import base64
import json
import os
from pathlib import Path
import re


def patch_source(source, encoded, profile='public-support'):
    config = json.loads(base64.b64decode(encoded, validate=True))
    override = config.get('override-settings', {})
    if profile not in ('public-support', 'technician'):
        raise ValueError('Unknown signed client preset')
    direction = 'incoming' if profile == 'public-support' else 'both'
    if (config.get('conn-type', 'both') != direction or config.get('password') or config.get('salt')
            or override.get('approve-mode') != 'click'
            or override.get('allow-auto-update') != 'N'
            or override.get('allow-logon-screen-password') != 'N'):
        raise ValueError('Only attended configurations matching the selected preset can be embedded')
    marker = '// RDGEN_PUBLIC_SUPPORT_CONFIG'
    constant = json.dumps(encoded)
    if marker in source:
        if f'let config = {constant};' not in source:
            raise ValueError('Source already contains a different embedded configuration')
        return source
    loader = re.compile(r'(?ms)^pub fn load_custom_client\(\) \{.*?^\}')
    reader = re.compile(r'(?ms)^pub fn read_custom_client\(config: &str\) \{.*?^\}')
    if len(loader.findall(source)) != 1 or len(reader.findall(source)) != 1:
        raise ValueError('RustDesk custom-client entry points changed; refusing to patch')
    body = reader.search(source).group()
    verification = re.compile(
        r'    const KEY: &str = "[^"\n]+";\n'
        r'    let Some\(pk\) = get_rs_pk\(KEY\) else \{\n.*?    \};\n'
        r'    let Ok\(data\) = sign::verify\(&data, &pk\) else \{\n.*?    \};\n', re.S)
    body, count = verification.subn('', body)
    if count != 1 or 'serde_json::from_slice' not in body:
        raise ValueError('RustDesk custom-client verification changed; refusing to patch')
    body = body.replace('pub fn read_custom_client(config: &str) {',
                        f'pub fn read_custom_client(_config: &str) {{\n    {marker}\n    let config = {constant};', 1)
    source = reader.sub(lambda match: body, source, count=1)
    return loader.sub(lambda match: f'pub fn load_custom_client() {{\n    read_custom_client({constant});\n}}', source, count=1)


if __name__ == '__main__':
    path = Path('src/common.rs')
    path.write_text(patch_source(path.read_text(encoding='utf-8'), os.environ['custom'],
                                 os.environ.get('BUILD_PROFILE', 'public-support')), encoding='utf-8')
