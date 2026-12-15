"""Sign and notarize built bundles without running any code from the build."""

import base64
import hashlib
import json
import os
from pathlib import Path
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
            # Mach-O files first, then nested frameworks/bundles from deepest
            # to shallowest, then the main bundle. No --deep signing shortcut.
            paths = sorted(app.rglob('*'), key=lambda p: len(p.parts), reverse=True)
            magic = {b'\xfe\xed\xfa\xce', b'\xce\xfa\xed\xfe', b'\xfe\xed\xfa\xcf',
                     b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xbe\xba\xfe\xca',
                     b'\xca\xfe\xba\xbf', b'\xbf\xba\xfe\xca'}
            for path in paths:
                if path.is_symlink() or not path.is_file():
                    continue
                with path.open('rb') as file:
                    is_macho = file.read(4) in magic
                if is_macho:
                    run(*base, str(path))
            for path in paths:
                if path.is_dir() and not path.is_symlink() and path.suffix in ('.framework', '.app', '.xpc', '.bundle'):
                    run(*base, str(path))
            run(*base, '--entitlements', str(entitlements), str(app))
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
