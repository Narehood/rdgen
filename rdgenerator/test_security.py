import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import sys
import tarfile
from unittest import mock
import uuid

from django.conf import settings
from django.test import Client, SimpleTestCase, TestCase, override_settings
import pyzipper

from .api_views import validate_generate_params
from .models import GithubRun
from .forms import GenerateForm
from .policy import enforce_public_support_policy
from .presets import BRANDING_DIRECTORY
from .versions import is_supported_version
from .views import generate_custom_client


@override_settings(RDGEN_USERNAME='michael', RDGEN_PASSWORD='browser-password',
                   RDGEN_API_TOKEN='operator-token', RDGEN_RUNNER_TOKEN='runner-token')
class AuthenticationTests(TestCase):
    def test_unauthenticated_requests_cannot_operate_or_replace_downloads(self):
        for path in ('/', '/generator', '/api/generate', '/get_zip', '/get_png',
                     '/save_custom_client', '/updategh', '/cleanzip', '/download'):
            with self.subTest(path=path):
                self.assertEqual(self.client.post(path).status_code, 401)

    def test_runner_cannot_submit_builds(self):
        for path in ('/generator', '/api/generate', '/download'):
            response = self.client.post(path, HTTP_AUTHORIZATION='Bearer runner-token')
            self.assertEqual(response.status_code, 403)

    def test_runner_can_update_a_run_without_browser_csrf(self):
        run_uuid = str(uuid.uuid4())
        GithubRun.objects.create(uuid=run_uuid, status='in_progress')
        client = Client(enforce_csrf_checks=True)
        response = client.post('/updategh', {'uuid': run_uuid, 'status': 'success'},
                               content_type='application/json', HTTP_AUTHORIZATION='Bearer runner-token')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(GithubRun.objects.get(uuid=run_uuid).status, 'success')

    def test_basic_browser_authentication_still_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        credential = base64.b64encode(b'michael:browser-password').decode()
        response = client.post('/generator', HTTP_AUTHORIZATION='Basic ' + credential)
        self.assertEqual(response.status_code, 403)

    def test_authenticated_browser_can_submit_a_csrf_protected_form(self):
        client = Client(enforce_csrf_checks=True)
        credential = 'Basic ' + base64.b64encode(b'michael:browser-password').decode()
        with mock.patch('rdgenerator.forms.version_choices', return_value=[('1.5.4', '1.5.4')]), mock.patch('rdgenerator.forms.latest_release_version', return_value='1.5.4'):
            page = client.get('/generator', HTTP_AUTHORIZATION=credential)
            self.assertEqual(page.status_code, 200)
            token = client.cookies['csrftoken'].value
            response = client.post('/generator', {'csrfmiddlewaretoken': token}, HTTP_AUTHORIZATION=credential)
            # Incomplete form data returns validation errors, rather than
            # failing authentication/CSRF or dispatching a workflow.
            self.assertEqual(response.status_code, 200)

    def test_disabled_credentials_do_not_authenticate(self):
        with override_settings(RDGEN_API_TOKEN='', RDGEN_RUNNER_TOKEN=''):
            self.assertEqual(self.client.get('/', HTTP_AUTHORIZATION='Bearer ').status_code, 401)

    def test_health_check_discloses_no_configuration(self):
        self.assertEqual(self.client.get('/healthz').json(), {'status': 'ok'})

    @override_settings(ALLOWED_HOSTS=['localhost'])
    def test_invalid_host_is_rejected_even_with_credentials(self):
        self.assertEqual(self.client.get('/healthz', HTTP_HOST='attacker.example').status_code, 400)

    def test_legacy_dispatch_bypass_is_unroutable(self):
        for path in ('/startgh', '/creategh'):
            self.assertEqual(self.client.post(path, HTTP_AUTHORIZATION='Bearer operator-token').status_code, 404)

    def test_non_object_api_body_returns_validation_error(self):
        response = self.client.post('/api/generate', '[]', content_type='application/json',
                                    HTTP_AUTHORIZATION='Bearer operator-token')
        self.assertEqual(response.status_code, 400)


@override_settings(RDGEN_BUILD_PROFILE='public-support')
class PublicSupportPolicyTests(SimpleTestCase):
    def test_public_form_locks_security_choices_and_excludes_nightly(self):
        with mock.patch('rdgenerator.forms.version_choices', return_value=[('master', 'nightly'), ('1.5.4', '1.5.4')]), mock.patch('rdgenerator.forms.latest_release_version', return_value='1.5.4'):
            form = GenerateForm()
        for name in ('direction', 'passApproveMode', 'permanentPassword', 'hidecm', 'enableDirectIP'):
            self.assertTrue(form.fields[name].disabled)
        self.assertEqual(form.fields['direction'].initial, 'incoming')
        self.assertEqual(form.fields['passApproveMode'].initial, 'click')
        self.assertNotIn('master', dict(form.fields['version'].choices))
        self.assertEqual(form.initial['appname'], 'Qutzl Support')
        self.assertEqual(form.initial['compname'], 'Qutzl LLC')
        self.assertEqual(form.initial['theme'], 'dark')

    def test_manual_options_cannot_reenable_password_or_outgoing_access(self):
        config = {'conn-type': 'both', 'password': 'shared-secret', 'salt': 'shared-salt',
                  'override-settings': {'approve-mode': 'password', 'direct-server': 'Y',
                                'allow-hide-cm': 'Y', 'allow-auto-update': 'Y', 'default-connect-password': 'shared-secret'},
                  'default-settings': {'password': 'shared-secret'}}
        enforce_public_support_policy(config)
        self.assertEqual(config['conn-type'], 'incoming')
        self.assertNotIn('password', config)
        self.assertNotIn('salt', config)
        override = config['override-settings']
        self.assertEqual(override['approve-mode'], 'click')
        self.assertEqual(override['direct-server'], 'N')
        self.assertEqual(override['allow-hide-cm'], 'N')
        self.assertEqual(override['allow-auto-update'], 'N')
        self.assertNotIn('default-connect-password', override)
        self.assertNotIn('password', config['default-settings'])

    def test_shell_metacharacters_cannot_enter_release_versions(self):
        for value in ('1.5.4-$(whoami)', "1.5.4-';whoami", '1.5.4-beta\nBAD=1'):
            self.assertFalse(is_supported_version(value))

    def test_api_rejects_non_string_build_fields_and_script_injection(self):
        for field, value in (('serverIP', []), ('appname', {}), ('urlLink', "https://example.com/';whoami"),
                             ('app_version', '1.5.4";whoami'), ('key', 'key\nPATH=bad')):
            with self.subTest(field=field):
                _, errors = validate_generate_params({'exename': 'support', 'version': '1.5.4', field: value})
                self.assertIn(field, errors)


@override_settings(ZIP_PASSWORD='archive-password', RDGEN_BUILD_PROFILE='public-support',
                   RUSTDESK_SERVER='support.example', RUSTDESK_PUBLIC_KEY='AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')
class BuildConfigurationTests(TestCase):
    def setUp(self):
        location = Path(__file__).resolve().parents[1] / '.github/scripts/build_config.py'
        spec = importlib.util.spec_from_file_location('rdgen_build_config', location)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        previous = os.getcwd()
        temporary = tempfile.TemporaryDirectory()
        os.chdir(temporary.name)
        self.addCleanup(temporary.cleanup)
        self.addCleanup(os.chdir, previous)

    def generate_config(self):
        github = mock.Mock(status_code=200)
        github.json.return_value = {'workflow_run_id': 123, 'html_url': ''}
        with mock.patch('rdgenerator.views.requests.post', return_value=github):
            result = generate_custom_client({
                'exename': 'support', 'version': '1.5.4', 'direction': 'both',
                'permanentPassword': 'should-not-ship',
                'update_public_key': 'must-not-enable-updates',
                'removeNewVersionNotif': False,
                'iconbase64': 'data:image/png;base64,' + base64.b64encode(b'obsolete exported icon').decode(),
                'logobase64': 'data:image/png;base64,' + base64.b64encode(b'obsolete exported logo').decode(),
                'overrideManual': 'conn-type=outgoing\napprove-mode=password\npassword=should-not-ship\ncustom-rendezvous-server=bad.example\nallow-auto-update=Y',
            }, 'https://rdgen.example.internal')
        self.assertTrue(result['success'], result)
        archive_path = next(Path('temp_zips').glob('*.zip'))
        with mock.patch.dict(os.environ, ZIP_PASSWORD=settings.ZIP_PASSWORD):
            return result, self.module.read_config(archive_path)

    def test_actual_generated_archive_satisfies_public_policy(self):
        result, config = self.generate_config()
        custom = json.loads(base64.b64decode(config['custom']))
        self.assertNotIn('should-not-ship', json.dumps(custom))
        self.assertEqual(custom['conn-type'], 'incoming')
        self.assertEqual(custom['override-settings']['approve-mode'], 'click')
        self.assertEqual(custom['override-settings']['allow-auto-update'], 'N')
        self.assertEqual(config['removeNewVersionNotif'], 'true')
        self.assertEqual(config['update_public_key'], '')
        branding = (BRANDING_DIRECTORY / 'qutzl-support.png').read_bytes()
        for name in ('icon.png', 'logo.png'):
            self.assertEqual(Path('png', result['uuid'], name).read_bytes(), branding)
        self.assertNotEqual(custom['override-settings']['custom-rendezvous-server'], 'bad.example')
        self.assertTrue(Path('temp_zips', f"secrets_{result['uuid']}.zip").is_file())

    def test_archive_cannot_inject_environment_names(self):
        _, config = self.generate_config()
        config['PATH'] = '/attacker'
        with self.assertRaises(ValueError):
            self.module.validate_config(config)

    def test_archive_cannot_reenable_outgoing_connections(self):
        _, config = self.generate_config()
        custom = json.loads(base64.b64decode(config['custom']))
        custom['conn-type'] = 'outgoing'
        config['custom'] = base64.b64encode(json.dumps(custom).encode()).decode()
        with self.assertRaises(ValueError):
            self.module.validate_config(config)

    @override_settings(RDGEN_ALLOWED_PLATFORMS=('windows', 'macos', 'linux'))
    def test_embedded_identity_matches_package_paths_and_native_installer_rules(self):
        for profile, platforms in (('technician', ('windows', 'macos')),
                                   ('public-support', ('windows', 'macos', 'linux'))):
            for platform in platforms:
                with self.subTest(profile=profile, platform=platform), override_settings(RDGEN_BUILD_PROFILE=profile):
                    result = generate_custom_client({'platform': platform, 'version': '1.5.5'},
                                                    'https://build.invalid', dispatch=False)
                    self.assertTrue(result['success'], result)
                    with mock.patch.dict(os.environ, ZIP_PASSWORD=settings.ZIP_PASSWORD, EXPECTED_BUILD_PROFILE=profile):
                        config = self.module.read_config(result['zip_path'])
                    custom = json.loads(base64.b64decode(config['custom']))
                    self.assertEqual(custom['app-name'], config['appname'])
                    self.assertRegex(custom['app-name'], r'^[A-Za-z0-9_][A-Za-z0-9_-]*$')

    def test_archive_rejects_a_display_label_as_the_application_identity(self):
        _, config = self.generate_config()
        custom = json.loads(base64.b64decode(config['custom']))
        custom['app-name'] = 'Qutzl Support'
        config['custom'] = base64.b64encode(json.dumps(custom).encode()).decode()
        with self.assertRaisesRegex(ValueError, 'application identity'):
            self.module.validate_config(config)

    def test_approved_server_cannot_be_replaced_in_transit(self):
        _, config = self.generate_config()
        with mock.patch.dict(os.environ, EXPECTED_RUSTDESK_SERVER='approved.example'):
            with self.assertRaises(ValueError):
                self.module.validate_config(config)

    @override_settings(RDGEN_ALLOWED_PLATFORMS=('windows', 'macos', 'linux'))
    def test_linux_client_uses_a_valid_lowercase_package_name_and_attended_policy(self):
        result = generate_custom_client({'platform': 'linux', 'version': '1.5.5'},
                                        'https://build.invalid', dispatch=False)
        self.assertTrue(result['success'], result)
        with mock.patch.dict(os.environ, ZIP_PASSWORD=settings.ZIP_PASSWORD):
            config = self.module.read_config(result['zip_path'])
        self.assertEqual(config['appname'], 'qutzlsupport')
        self.assertEqual(config['filename'], 'qutzlsupport-linux')
        custom = json.loads(base64.b64decode(config['custom']))
        self.assertEqual(custom['conn-type'], 'incoming')
        self.assertEqual(custom['override-settings']['approve-mode'], 'click')

    @override_settings(RDGEN_BUILD_PROFILE='technician')
    def test_direct_technician_preset_needs_no_service_and_keeps_click_approval(self):
        with mock.patch('rdgenerator.views.requests.post') as dispatch:
            result = generate_custom_client({'version': '1.5.4'}, 'https://build.invalid', dispatch=False)
        dispatch.assert_not_called()
        self.assertTrue(result['success'], result)
        with mock.patch.dict(os.environ, ZIP_PASSWORD=settings.ZIP_PASSWORD, EXPECTED_BUILD_PROFILE='technician'):
            config = self.module.read_config(result['zip_path'])
        custom = json.loads(base64.b64decode(config['custom']))
        self.assertEqual(custom.get('conn-type', 'both'), 'both')
        self.assertEqual(custom['override-settings']['approve-mode'], 'click')
        self.assertEqual(custom['override-settings']['allow-auto-update'], 'N')
        self.assertNotIn('password', custom)
        branding = (BRANDING_DIRECTORY / 'qutzl-support.png').read_bytes()
        for name in ('icon.png', 'logo.png'):
            self.assertEqual(Path('png', result['uuid'], name).read_bytes(), branding)
        with self.assertRaises(ValueError):
            self.module.validate_config(config)  # A technician archive cannot become a public CLIENT build.


class ProtectedArtifactTests(SimpleTestCase):
    def setUp(self):
        location = Path(__file__).resolve().parents[1] / '.github/scripts/artifact_crypto.py'
        spec = importlib.util.spec_from_file_location('rdgen_artifact_crypto', location)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        patcher = mock.patch.dict(os.environ, PRIVATE_ARTIFACT_PASSWORD='test-artifact-password-with-at-least-32-characters')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_encrypted_round_trip_preserves_files_and_rejects_wrong_password(self):
        source = self.root / 'private'
        source.mkdir()
        payload = b'Technician client executable test payload'
        (source / 'client.exe').write_bytes(payload)
        archive = self.root / 'secured.zip'
        self.module.pack(source, archive)
        self.assertNotIn(payload, archive.read_bytes())
        self.module.unpack(archive, self.root / 'restored')
        self.assertEqual((self.root / 'restored/client.exe').read_bytes(), payload)
        with mock.patch.dict(os.environ, PRIVATE_ARTIFACT_PASSWORD='wrong-password-with-at-least-32-characters'):
            with self.assertRaises(RuntimeError):
                self.module.unpack(archive, self.root / 'wrong')

    def test_archive_cannot_write_outside_destination(self):
        archive = self.root / 'malicious.zip'
        with pyzipper.AESZipFile(archive, 'w', encryption=pyzipper.WZ_AES) as target:
            target.setpassword(self.module.password())
            target.writestr('../escape.exe', b'not allowed')
        with self.assertRaises(ValueError):
            self.module.unpack(archive, self.root / 'destination')
        self.assertFalse((self.root / 'escape.exe').exists())

    def test_plaintext_archive_is_rejected_for_technician_delivery(self):
        archive = self.root / 'plaintext.zip'
        with pyzipper.AESZipFile(archive, 'w') as target:
            target.writestr('client.exe', b'not encrypted')
        with self.assertRaises(ValueError):
            self.module.unpack(archive, self.root / 'destination')


class DeliveryPolicyTests(SimpleTestCase):
    def setUp(self):
        scripts = str(Path(__file__).resolve().parents[1] / 'scripts')
        sys.path.insert(0, scripts)
        self.addCleanup(sys.path.remove, scripts)
        import collect_builds
        import publish_client
        self.collector = collect_builds
        self.publisher = publish_client
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def source_archive(self, path, profile):
        data = json.dumps({'rdgen_commit': 'a' * 40, 'rustdesk_commit': 'b' * 40,
                           'profile': profile}).encode()
        with tarfile.open(path, 'w:gz') as archive:
            info = tarfile.TarInfo('./rdgen-build.json')
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))

    def test_technician_publication_is_rejected_before_any_network_request(self):
        (self.root / 'manifest.json').write_text('{"profile":"technician"}', encoding='utf-8')
        with mock.patch.object(self.publisher, 'verify_run') as network:
            with self.assertRaisesRegex(ValueError, 'Technician'):
                self.publisher.publish(self.root, {}, upload=True, site_aliases=True)
        network.assert_not_called()

    def publication_fixture(self, platform):
        prefix = f'qutzlsupport-client-1.5.4-{platform}-r123-'
        for suffix in self.publisher.SITE_ALIASES[platform]:
            path = self.root / (prefix + suffix)
            if suffix.endswith('.tar.gz'):
                self.source_archive(path, 'public-support')
            else:
                path.write_bytes(b'approved-client-bytes-' + suffix.encode())
                path.with_name(path.name + '.sha256').write_text(
                    f'{self.collector.digest(path)}  {path.name}\n', encoding='utf-8')
        manifest = {'profile': 'public-support', 'platform': platform, 'version': '1.5.4',
                    'run_id': 123, 'rdgen_commit': 'a' * 40,
                    'files': [{'name': p.name, 'sha256': self.collector.digest(p), 'size': p.stat().st_size}
                              for p in self.root.iterdir()]}
        (self.root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')

    def test_linux_publication_accepts_every_delivered_package_format(self):
        self.publication_fixture('linux')
        with mock.patch.object(self.publisher, 'verify_run', return_value=({'head_sha': 'a' * 40}, '1.5.4')):
            plan = self.publisher.publication_plan(self.root, {'public_base_url': 'https://downloads.example.com'})
        self.assertTrue({'.deb', '.rpm', '.AppImage'} <= {path.suffix for path, _ in plan})

    def test_alias_checksums_name_public_downloads_and_preserve_approved_binary_bytes(self):
        self.publication_fixture('windows')
        with mock.patch.object(self.publisher, 'verify_run', return_value=({'head_sha': 'a' * 40}, '1.5.4')):
            plan = self.publisher.publication_plan(self.root, {'public_base_url': 'https://downloads.example.com'})
        with tempfile.TemporaryDirectory() as staging:
            aliases = dict((key, path) for path, key in self.publisher.site_alias_plan(self.root, plan, staging))
            original = self.root / 'qutzlsupport-client-1.5.4-windows-r123-qutzlsupport-win64.exe'
            self.assertEqual(aliases['qutzlsupport-win64.exe'], original)
            self.assertEqual(aliases['qutzlsupport-win64.exe.sha256'].read_text().strip(),
                             self.collector.digest(original) + '  qutzlsupport-win64.exe')
            self.assertTrue(aliases['qutzlsupport-source-windows.tar.gz'].is_file())
        self.collector.verify_checksums(self.root)

    def test_missing_site_package_blocks_all_uploads(self):
        self.publication_fixture('windows')
        manifest_path = self.root / 'manifest.json'
        manifest = json.loads(manifest_path.read_text())
        for item in list(manifest['files']):
            if item['name'].endswith(('.msi', '.msi.sha256')):
                (self.root / item['name']).unlink()
                manifest['files'].remove(item)
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        with mock.patch.object(self.publisher, 'verify_run', return_value=({'head_sha': 'a' * 40}, '1.5.4')):
            with mock.patch.object(self.publisher, 'upload_object') as upload:
                with self.assertRaisesRegex(ValueError, 'Missing CLIENT package'):
                    self.publisher.publish(self.root, {'public_base_url': 'https://downloads.example.com'},
                                           upload=True, site_aliases=True)
        upload.assert_not_called()

    def test_publication_checks_uncompressed_length_etag_and_mutable_alias_cache(self):
        import hashlib
        binary = self.root / 'client.exe'
        binary.write_bytes(b'approved-client-binary')
        config = {'wrangler_cli': 'wrangler.js', 'bucket': 'support', 'account_id': 'account',
                  'public_base_url': 'https://downloads.example.com'}
        response = mock.Mock(status_code=200, headers={'Content-Length': str(binary.stat().st_size),
                                                     'ETag': '"' + hashlib.md5(binary.read_bytes()).hexdigest() + '"'})
        with mock.patch.object(self.publisher.subprocess, 'run') as command:
            with mock.patch.object(self.publisher.requests, 'head', return_value=response) as head:
                self.publisher.upload_object(binary, 'client.exe', config, stable=True)
                self.assertIn('public, max-age=0, must-revalidate', command.call_args.args[0])
                self.assertEqual(head.call_args.kwargs['headers']['Accept-Encoding'], 'identity')
                response.headers['ETag'] = '"different-content"'
                with self.assertRaisesRegex(ValueError, 'uploaded bytes'):
                    self.publisher.upload_object(binary, 'client.exe', config)

    def test_preview_collection_requires_the_reviewed_windows_technician_commit(self):
        run = {'conclusion': 'success', 'head_branch': 'security/private-signed-builder',
               'head_sha': 'a' * 40, 'event': 'workflow_dispatch',
               'path': '.github/workflows/generator-windows.yml',
               'repository': {'full_name': 'Narehood/rdgen'},
               'display_title': 'Qutzl Support | windows | technician | 1.5.5'}
        with mock.patch.object(self.collector, 'gh', return_value=json.dumps(run)):
            self.collector.verify_run(123, 'technician', 'windows', preview_commit='a' * 40)
            for commit in (None, 'b' * 40):
                with self.assertRaises(ValueError):
                    self.collector.verify_run(123, 'technician', 'windows', preview_commit=commit)
            with self.assertRaises(ValueError):
                self.collector.verify_run(123, 'public-support', 'windows', preview_commit='a' * 40)

    def test_publication_requires_unchanged_binaries_checksums_and_source(self):
        prefix = 'qutzlsupport-client-1.5.4-windows-r123-'
        binary = self.root / (prefix + 'client.exe')
        binary.write_bytes(b'test-signed-artifact-placeholder')
        checksum = binary.with_name(binary.name + '.sha256')
        checksum.write_text(f'{self.collector.digest(binary)}  {binary.name}\n', encoding='utf-8')
        self.source_archive(self.root / (prefix + 'source.tar.gz'), 'public-support')
        manifest = {'profile': 'public-support', 'platform': 'windows', 'version': '1.5.4',
                    'run_id': 123, 'rdgen_commit': 'a' * 40,
                    'files': [{'name': p.name, 'sha256': self.collector.digest(p), 'size': p.stat().st_size}
                              for p in self.root.iterdir()]}
        (self.root / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        with mock.patch.object(self.publisher, 'verify_run', return_value=({'head_sha': 'a' * 40}, '1.5.4')):
            plan = self.publisher.publication_plan(self.root, {'public_base_url': 'https://downloads.example.com'})
            self.assertEqual(len(plan), 3)
            binary.write_bytes(b'changed-after-collection')
            with self.assertRaises(ValueError):
                self.publisher.publication_plan(self.root, {'public_base_url': 'https://downloads.example.com'})

    def test_encrypted_technician_collection_preserves_preset_and_versioned_checksums(self):
        run = {'conclusion': 'success', 'head_branch': 'master', 'event': 'workflow_dispatch',
               'path': '.github/workflows/generator-macos.yml',
               'repository': {'full_name': 'Narehood/rdgen'},
               'display_title': 'Qutzl Support | macos | technician | 1.5.4',
               'head_sha': 'a' * 40, 'html_url': 'https://github.com/Narehood/rdgen/actions/runs/123'}
        location = Path(__file__).resolve().parents[1] / '.github/scripts/artifact_crypto.py'
        spec = importlib.util.spec_from_file_location('artifact_crypto_fixture', location)
        artifact_crypto = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(artifact_crypto)

        def fake_gh(*args):
            if args[0] == 'api':
                return json.dumps(run)
            name = args[args.index('--name') + 1]
            destination = Path(args[args.index('--dir') + 1])
            destination.mkdir()
            content = self.root / ('fixture-' + name)
            content.mkdir()
            if name.startswith('client-signed-'):
                dmg = content / (name + '.dmg')
                dmg.write_bytes(name.encode())
                dmg.with_name(dmg.name + '.sha256').write_text(
                    f'{self.collector.digest(dmg)}  {dmg.name}\n', encoding='utf-8')
            else:
                self.source_archive(content / 'packaging-source.tar.gz', 'technician')
            artifact_crypto.pack(content, destination / 'secured.zip')
            return ''

        with mock.patch.dict(os.environ, PRIVATE_ARTIFACT_PASSWORD='test-artifact-password-with-at-least-32-characters'):
            with mock.patch.object(self.collector, 'gh', side_effect=fake_gh):
                destination = self.collector.collect(123, 'technician', 'macos', self.root / 'Downloads')
        self.collector.verify_checksums(destination)
        manifest = json.loads((destination / 'manifest.json').read_text(encoding='utf-8'))
        self.assertIn('Technician', destination.parts)
        self.assertEqual(manifest['profile'], 'technician')
        self.assertEqual(len(list(destination.glob('*.dmg'))), 2)
        self.assertTrue(all(item['name'].startswith('qutzlsupport-technician-') for item in manifest['files']))


class NativeSigningFailureTests(SimpleTestCase):
    def test_macos_helpers_are_signed_before_the_main_bundle_executable(self):
        import plistlib
        location = Path(__file__).resolve().parents[1] / '.github/scripts/sign_macos.py'
        spec = importlib.util.spec_from_file_location('rdgen_sign_order', location)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as temporary:
            app = Path(temporary) / 'QutzlSupport.app'
            executable = app / 'Contents/MacOS/QutzlSupport'
            executable.parent.mkdir(parents=True)
            executable.write_bytes(b'\xcf\xfa\xed\xfe' + b'main')
            service = executable.with_name('service')
            service.write_bytes(b'\xcf\xfa\xed\xfe' + b'helper')
            (app / 'Contents/Info.plist').write_bytes(plistlib.dumps({'CFBundleExecutable': executable.name}))
            framework = app / 'Contents/Frameworks/Plugin.framework'
            (framework / 'Resources').mkdir(parents=True)
            (framework / 'Resources/Info.plist').write_bytes(plistlib.dumps({'CFBundleExecutable': 'Plugin'}))
            (framework / 'Plugin').write_bytes(b'\xcf\xfa\xed\xfe' + b'plugin')
            with mock.patch.object(module, 'run') as command:
                module.sign_contents(app, ('codesign', '--sign', 'test-identity'), Path('entitlements.plist'))
            signed = [call.args[-1] for call in command.call_args_list]
            self.assertLess(signed.index(str(service)), signed.index(str(app)))
            self.assertLess(signed.index(str(framework)), signed.index(str(app)))
            self.assertNotIn(str(executable), signed)
            self.assertNotIn(str(framework / 'Plugin'), signed)
            self.assertIn('--entitlements', command.call_args_list[-1].args)

    def test_apple_rejection_never_staples_or_delivers_a_failed_submission(self):
        location = Path(__file__).resolve().parents[1] / '.github/scripts/sign_macos.py'
        spec = importlib.util.spec_from_file_location('rdgen_sign_macos', location)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with mock.patch.dict(os.environ, APPLE_API_KEY_ID='test-id', APPLE_API_ISSUER='test-issuer'):
            with mock.patch.object(module, 'run', return_value=mock.Mock(stdout='{"status":"Invalid","id":"test-submission"}')) as command:
                with self.assertRaises(ValueError):
                    module.notarize(Path('unsigned.dmg'), Path('test-key.p8'))
                command.assert_called_once()


class PackagingRecoveryTests(SimpleTestCase):
    def load_helper(self, name):
        location = Path(__file__).resolve().parents[1] / f'.github/scripts/{name}.py'
        spec = importlib.util.spec_from_file_location(name, location)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_generated_flutter_absolute_link_is_skipped_during_source_restore(self):
        module = self.load_helper('extract_source')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with tarfile.open(root / 'source.tar.gz', 'w:gz') as archive:
                source = tarfile.TarInfo('./Cargo.toml')
                source.size = 4
                archive.addfile(source, io.BytesIO(b'test'))
                link = tarfile.TarInfo('./flutter/linux/flutter/ephemeral/.plugin_symlinks/desktop_drop')
                link.type = tarfile.SYMTYPE
                link.linkname = '/runner/cache/desktop_drop'
                archive.addfile(link)
            module.extract(root / 'source.tar.gz', root / 'output')
            self.assertEqual((root / 'output/Cargo.toml').read_bytes(), b'test')
            self.assertFalse((root / 'output/flutter').exists())

    def test_source_restore_still_rejects_traversal_and_external_links(self):
        module = self.load_helper('extract_source')
        for name, target in (('../escape', None), ('source/link', '/outside')):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                with tarfile.open(root / 'source.tar.gz', 'w:gz') as archive:
                    member = tarfile.TarInfo(name)
                    if target:
                        member.type = tarfile.SYMTYPE
                        member.linkname = target
                    archive.addfile(member)
                with self.assertRaises(tarfile.FilterError):
                    module.extract(root / 'source.tar.gz', root / 'output')
                self.assertFalse((root / 'escape').exists())

    def test_reuse_requires_exact_preset_revision_and_successful_payload_signing(self):
        module = self.load_helper('validate_windows_resume')
        run = {'repository': {'full_name': 'Narehood/rdgen'}, 'head_sha': 'a' * 40,
               'event': 'workflow_dispatch', 'path': '.github/workflows/generator-windows.yml',
               'head_branch': 'security/private-signed-builder',
               'display_title': 'Qutzl Support | windows | technician | 1.5.5'}
        jobs = {'jobs': [{'name': 'Build Windows (x64)', 'conclusion': 'success'},
                         {'name': 'sign-payload / sign', 'conclusion': 'success'}]}
        with mock.patch.object(module, 'get', side_effect=[run, jobs]):
            module.validate('123', 'a' * 40, 'technician', '1.5.5')
        for commit, profile in (('b' * 40, 'technician'), ('a' * 40, 'public-support')):
            with self.subTest(commit=commit, profile=profile):
                with mock.patch.object(module, 'get', return_value=run):
                    with self.assertRaises(ValueError):
                        module.validate('123', commit, profile, '1.5.5')
        jobs['jobs'][1]['conclusion'] = 'failure'
        with mock.patch.object(module, 'get', side_effect=[run, jobs]):
            with self.assertRaisesRegex(ValueError, 'not successfully signed'):
                module.validate('123', 'a' * 40, 'technician', '1.5.5')

    def test_macos_reuse_requires_both_architectures_and_the_latest_successful_attempt(self):
        module = self.load_helper('validate_macos_resume')
        run = {'repository': {'full_name': 'Narehood/rdgen'}, 'head_sha': 'a' * 40,
               'event': 'workflow_dispatch', 'path': '.github/workflows/generator-macos.yml',
               'head_branch': 'security/private-signed-builder',
               'display_title': 'Qutzl Support | macos | technician | 1.5.5'}
        jobs = {'jobs': [{'id': 1, 'name': 'x86_64-apple-darwin', 'conclusion': 'failure'},
                         {'id': 2, 'name': 'aarch64-apple-darwin', 'conclusion': 'success'},
                         {'id': 3, 'name': 'x86_64-apple-darwin', 'conclusion': 'success'}]}
        with mock.patch.object(module, 'get', side_effect=[run, jobs]):
            module.validate('123', 'a' * 40, 'technician', '1.5.5')
        jobs['jobs'].append({'id': 4, 'name': 'aarch64-apple-darwin', 'conclusion': 'failure'})
        with mock.patch.object(module, 'get', side_effect=[run, jobs]):
            with self.assertRaisesRegex(ValueError, 'Both Mac architectures'):
                module.validate('123', 'a' * 40, 'technician', '1.5.5')

    def test_windows_acceptance_retry_requires_final_installer_signing(self):
        module = self.load_helper('validate_windows_resume')
        run = {'repository': {'full_name': 'Narehood/rdgen'}, 'head_sha': 'a' * 40,
               'event': 'workflow_dispatch', 'path': '.github/workflows/generator-windows.yml',
               'head_branch': 'security/private-signed-builder',
               'display_title': 'Qutzl Support | windows | technician | 1.5.5'}
        jobs = {'jobs': [{'name': 'Build Windows (x64)', 'conclusion': 'success'},
                         {'name': 'sign-payload / sign', 'conclusion': 'success'}]}
        with mock.patch.object(module, 'get', side_effect=[run, jobs]):
            with self.assertRaisesRegex(ValueError, 'Source installers'):
                module.validate('123', 'a' * 40, 'technician', '1.5.5', require_installers=True)
        jobs['jobs'].append({'name': 'sign-installers / sign', 'conclusion': 'success'})
        with mock.patch.object(module, 'get', side_effect=[run, jobs]):
            module.validate('123', 'a' * 40, 'technician', '1.5.5', require_installers=True)
