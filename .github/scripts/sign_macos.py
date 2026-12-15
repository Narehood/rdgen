"""Sign and notarize built bundles without running any code from the build."""

import base64
import hashlib
import json
import os
from pathlib import Path
import plistlib
import secrets
import shutil
import subprocess
import tarfile
import tempfile


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def notarize(path, api_key, staple=True):
    if api_key is not None:
        authentication = ['--key', str(api_key), '--key-id', os.environ['APPLE_API_KEY_ID']]
        if os.environ.get('APPLE_API_ISSUER'):
            authentication.extend(['--issuer', os.environ['APPLE_API_ISSUER']])
    else:
        authentication = ['--apple-id', os.environ['APPLE_ID'],
                          '--password', os.environ['APPLE_APP_SPECIFIC_PASSWORD'],
                          '--team-id', os.environ['APPLE_TEAM_ID']]
        if not all(authentication[1::2]):
            raise ValueError('Apple notarization credentials are missing')
    result = run('xcrun', 'notarytool', 'submit', str(path), *authentication,
                 '--wait', '--timeout', '30m', '--output-format', 'json', capture_output=True, text=True)
    report = json.loads(result.stdout)
    if report.get('status') != 'Accepted':
        raise ValueError(f"Apple notarization failed: {report.get('id')} ({report.get('status')})")
    if staple:
        run('xcrun', 'stapler', 'staple', str(path))
        run('xcrun', 'stapler', 'validate', str(path))


def sign_contents(app, base, entitlements):
    paths = sorted(app.rglob('*'), key=lambda p: len(p.parts), reverse=True)
    bundles = [p for p in paths if p.is_dir() and not p.is_symlink()
               and p.suffix in ('.framework', '.app', '.xpc', '.bundle')]
    # Signing a bundle's main executable can cause codesign to inspect the
    # containing bundle. Leave it to the bundle pass after helpers are signed.
    bundle_executables = set()
    for bundle in bundles + [app]:
        for info in (bundle / 'Contents/Info.plist', bundle / 'Resources/Info.plist', bundle / 'Info.plist'):
            if not info.is_file():
                continue
            metadata = plistlib.loads(info.read_bytes())
            executable = metadata.get('CFBundleExecutable')
            if executable:
                if not isinstance(executable, str) or '/' in executable or '\\' in executable or executable in ('.', '..'):
                    raise ValueError('Invalid bundle executable name')
                candidates = (bundle / 'Contents/MacOS' / executable, bundle / executable)
                matches = [p.resolve() for p in candidates if p.is_file()]
                if not matches or any(not p.is_relative_to(app.resolve()) for p in matches):
                    raise ValueError('Bundle executable is missing or outside the application')
                bundle_executables.update(matches)
            break
    magic = {b'\xfe\xed\xfa\xce', b'\xce\xfa\xed\xfe', b'\xfe\xed\xfa\xcf',
             b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca',
             b'\xca\xfe\xba\xbf', b'\xbf\xba\xfe\xca'}
    for path in paths:
        if path.is_symlink() or not path.is_file() or path.resolve() in bundle_executables:
            continue
        with path.open('rb') as file:
            is_macho = file.read(4) in magic
        if is_macho:
            run(*base, str(path))
    for bundle in bundles:
        run(*base, str(bundle))
    run(*base, '--entitlements', str(entitlements), str(app))


def main():
    identity = os.environ['MACOS_SIGNING_IDENTITY']
    if not identity.startswith('Developer ID Application: '):
        raise ValueError('A Developer ID Application identity is required')
    archive_path = Path(os.environ['APP_ARCHIVE'])
    entitlements = Path(__file__).with_name('macos-entitlements.plist').resolve()
    output = Path('signed').resolve()
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.environ['RUNNER_TEMP']) as temporary:
        root = Path(temporary)
        keychain = root / 'signing.keychain-db'
        certificate = root / 'certificate.p12'
        api_key = root / 'AuthKey.p8' if os.environ.get('APPLE_API_PRIVATE_KEY_BASE64') else None
        certificate.write_bytes(base64.b64decode(os.environ['MACOS_P12_BASE64'], validate=True))
        if api_key is not None:
            api_key.write_bytes(base64.b64decode(os.environ['APPLE_API_PRIVATE_KEY_BASE64'], validate=True))
            api_key.chmod(0o600)
        certificate.chmod(0o600)
        password = secrets.token_urlsafe(48)
        print(f'::add-mask::{password}', flush=True)
        run('security', 'create-keychain', '-p', password, str(keychain))
        try:
            run('security', 'set-keychain-settings', '-lut', '3600', str(keychain))
            run('security', 'unlock-keychain', '-p', password, str(keychain))
            run('security', 'import', str(certificate), '-k', str(keychain),
                '-P', os.environ['MACOS_P12_PASSWORD'], '-T', '/usr/bin/codesign')
            run('security', 'set-key-partition-list', '-S', 'apple-tool:,apple:,codesign:',
                '-s', '-k', password, str(keychain), stdout=subprocess.DEVNULL)
            run('security', 'list-keychains', '-d', 'user', '-s', str(keychain))
            bundle_dir = root / 'bundle'
            bundle_dir.mkdir()
            with tarfile.open(archive_path) as archive:
                archive.extractall(bundle_dir, filter='data')
            apps = list(bundle_dir.glob('*.app'))
            if len(apps) != 1:
                raise ValueError('Expected exactly one application bundle')
            app = apps[0]
            run('xattr', '-cr', str(app))
            base = ('codesign', '--force', '--timestamp', '--options', 'runtime',
                    '--keychain', str(keychain), '--sign', identity)
            sign_contents(app, base, entitlements)
            run('codesign', '--verify', '--deep', '--strict', '--verbose=2', str(app))
            zip_path = root / 'notarize.zip'
            run('ditto', '-c', '-k', '--keepParent', str(app), str(zip_path))
            notarize(zip_path, api_key, staple=False)
            run('xcrun', 'stapler', 'staple', str(app))
            run('xcrun', 'stapler', 'validate', str(app))
            run('spctl', '--assess', '--type', 'execute', '--verbose=2', str(app))
            image_root = root / 'image'
            image_root.mkdir()
            shutil.move(str(app), image_root / app.name)
            (image_root / 'Applications').symlink_to('/Applications')
            dmg = output / (os.environ['DOWNLOAD_NAME'] + '.dmg')
            run('hdiutil', 'create', '-volname', app.stem, '-srcfolder', str(image_root),
                '-ov', '-format', 'UDZO', str(dmg))
            run('codesign', '--force', '--timestamp', '--keychain', str(keychain), '--sign', identity, str(dmg))
            notarize(dmg, api_key)
            run('spctl', '--assess', '--type', 'open', '--context', 'context:primary-signature', str(dmg))
            checksum = hashlib.sha256(dmg.read_bytes()).hexdigest()
            dmg.with_suffix('.dmg.sha256').write_text(f'{checksum}  {dmg.name}\n')
        finally:
            run('security', 'delete-keychain', str(keychain))


if __name__ == '__main__':
    main()
