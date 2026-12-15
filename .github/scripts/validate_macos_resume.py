"""Authorize signing retries from exact, successfully compiled Mac artifacts."""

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


def validate(run_id, commit, profile, version):
    if not run_id.isdigit() or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('Specify an exact source run and build commit')
    run = get('actions/runs/' + run_id)
    if (run['repository']['full_name'] != 'Narehood/rdgen'
            or run['head_sha'] != commit or run['event'] != 'workflow_dispatch'
            or run['path'] != '.github/workflows/generator-macos.yml'
            or run['head_branch'] not in ('master', 'security/private-signed-builder')
            or profile not in ('public-support', 'technician')
            or run['display_title'] != f'Qutzl Support | macos | {profile} | {version}'):
        raise ValueError('Source build provenance does not match the requested client')
    jobs = get('actions/runs/' + run_id + '/jobs?filter=all&per_page=100')['jobs']
    if len(jobs) >= 100:
        raise ValueError('Too many build attempts; start a fresh build')
    latest = {j['name']: j for j in sorted(jobs, key=lambda j: j['id'])}
    for name in ('x86_64-apple-darwin', 'aarch64-apple-darwin'):
        if latest.get(name, {}).get('conclusion') != 'success':
            raise ValueError('Both Mac architectures must have compiled successfully')
    print('Verified both compiled Mac applications for a signing retry.')


if __name__ == '__main__':
    validate(os.environ['SOURCE_RUN'], os.environ['SOURCE_COMMIT'],
             os.environ['BUILD_PROFILE'], os.environ['APP_VERSION'] or os.environ['SOURCE_VERSION'])
