"""Allow packaging retries only from a verified signed build in this repository."""

import json
import os
import re
import urllib.request


def get(path):
    request = urllib.request.Request('https://api.github.com/repos/Narehood/rdgen/' + path,
                                    headers={'Authorization': 'Bearer ' + os.environ['GITHUB_TOKEN'],
                                             'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def validate(run_id, commit, profile, version, require_installers=False):
    if not run_id.isdigit() or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Specify an exact source run and build commit')
    run = get('actions/runs/' + run_id)
    if (run['repository']['full_name'] != 'Narehood/rdgen'
            or run['head_sha'] != commit or run['event'] != 'workflow_dispatch'
            or run['path'] != '.github/workflows/generator-windows.yml'
            or run['head_branch'] not in ('master', 'security/private-signed-builder')
            or profile not in ('public-support', 'technician')
            or run['display_title'] != f'Qutzl Support | windows | {profile} | {version}'):
        raise ValueError('Source build provenance does not match the requested client')
    jobs = get('actions/runs/' + run_id + '/jobs?per_page=100')['jobs']
    if not any(j['name'].startswith('Build Windows') and j['conclusion'] == 'success' for j in jobs):
        raise ValueError('Source client did not compile successfully')
    if not any(j['name'] == 'sign-payload / sign' and j['conclusion'] == 'success' for j in jobs):
        raise ValueError('Source payload was not successfully signed and verified')
    if require_installers and not any(j['name'] == 'sign-installers / sign' and j['conclusion'] == 'success' for j in jobs):
        raise ValueError('Source installers were not successfully signed and verified')
    print('Verified the original compiled and signed Windows payload for packaging reuse.')


if __name__ == '__main__':
    validate(os.environ['SOURCE_RUN'], os.environ['SOURCE_COMMIT'],
             os.environ['BUILD_PROFILE'], os.environ['APP_VERSION'] or os.environ['SOURCE_VERSION'],
             os.environ.get('REQUIRE_SIGNED_INSTALLERS') == 'true')
