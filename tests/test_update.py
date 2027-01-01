import hashlib
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import runpy
import subprocess
import stat
import tarfile
import tempfile
import unittest
from unittest import mock
import zipfile

SOURCE = Path(__file__).resolve().parents[1] / 'scripts/update.sh'
TEMPLATE = (SOURCE.parent / 'zenshi.rb.in').read_text()
DESKTOP_TEMPLATE = (SOURCE.parent / 'zenshi-desktop.rb.in').read_text()
PLUGIN_LIST = 'No CLI-installed plugins yet. Try: zenshi plugin discover\n'


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / 'scripts').mkdir()
        (self.root / 'scripts/zenshi-desktop.rb.in').write_text(DESKTOP_TEMPLATE)
        (self.root / 'Casks').mkdir()
        (self.root / 'Casks/zenshi-desktop.rb').write_text(DESKTOP_TEMPLATE.replace('@VERSION@', '0.1.22').replace(
            '@SHA256@', '05e754aadff0268ef777bf2de91f5a93477dfa8ff2031a59ae7333b1647a098b'))
        (self.root / 'Formula').mkdir()
        shutil.copyfile(SOURCE, self.root / 'scripts/update.sh')
        (self.root / 'scripts/zenshi.rb.in').write_text(TEMPLATE)
        self.formula = self.root / 'Formula/zenshi.rb'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        curl = self.bin / 'curl'
        curl.write_text('''#!/usr/bin/env python3
import os,sys,pathlib
root=pathlib.Path(os.environ['FIXTURE'])
url=sys.argv[-1]
(root/'requests').open('a').write(url+'\\n')
if (root/'require-q').exists() and sys.argv[1] != '-q':
    sys.stderr.write('curlrc was not disabled\\n')
    sys.exit(2)
if (root/'fail').exists():
    code,target,message=(root/'fail').read_text().split(' ',2)
    if target in url:
        sys.stderr.write(f'curl: ({code}) {message}\\n')
        sys.exit(int(code))
if (root/'mutate').exists() and 'api.github.com' in url:
    (root/'Formula/zenshi.rb').write_text('# concurrent edit\\n')
name='release.json' if 'api.github.com' in url else ('sum' if url.endswith('.sha256') else 'asset')
if (root/'interrupt').exists() and 'api.github.com' not in url:
    sys.stdout.buffer.write(b'partial download')
    sys.exit(18)
sys.stdout.buffer.write((root/name).read_bytes())
''')
        curl.chmod(0o755)
        gh = self.bin / 'gh'
        gh.write_text('''#!/usr/bin/env python3
import os,sys,pathlib,json
root=pathlib.Path(os.environ['FIXTURE'])
(root/'gh-requests').open('a').write(json.dumps(sys.argv[1:])+'\\n')
if (root/'gh-fail').exists():
    sys.stderr.write('gh: release request failed\\n')
    sys.exit(1)
sys.stdout.buffer.write((root/'release.json').read_bytes())
''')
        gh.chmod(0o755)
        for command in ('hdiutil', 'codesign', 'spctl', 'plutil', 'lipo'):
            tool = self.bin / command
            tool.write_text('''#!/bin/sh
set -eu
tool=${0##*/}
echo "$tool $*" >> "$FIXTURE/checks"
if [ "$tool $1" = "${FAIL_CHECK:-}" ] || [ "$tool $2" = "${FAIL_CHECK:-}" ]; then exit 1; fi
case "$tool $1" in
  'hdiutil attach')
    while [ "$1" != '-mountpoint' ]; do shift; done
    mkdir "$2/Zenshi.app" ;;
  'hdiutil detach') rmdir "$2/Zenshi.app" ;;
  'plutil -extract') echo "${APP_VERSION:-0.1.23}" ;;
esac
''')
            tool.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ['PATH'], FIXTURE=str(self.root))
        self.release()

    def release(self, version='0.1.15', script=None, extra=None, executable=True, shebang=True):
        if script is None:
            script = 'console.log(' + json.dumps(PLUGIN_LIST.rstrip('\n')) + ');'
        if shebang:
            script = '#!/usr/bin/env node\n' + script
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w:gz') as archive:
            files = {'./cli/package.json': b'{"type":"module"}', './cli/dist/bin.js': script.encode()}
            if extra:
                files.update(extra)
            for name, value in files.items():
                member = tarfile.TarInfo(name)
                member.size = len(value)
                member.mode = 0o755 if name == './cli/dist/bin.js' and executable else 0o644
                archive.addfile(member, io.BytesIO(value))
        raw = data.getvalue()
        name = f'zenshi-sidecar-{version}.tar.gz'
        digest = hashlib.sha256(raw).hexdigest()
        checksum = f'{digest}  {name}\n'.encode()
        self.meta = {'tag_name': f'v{version}', 'draft': False, 'prerelease': False, 'assets': [
            {'name': name, 'browser_download_url': f'https://github.com/Zenshi-dev/zenshi/releases/download/v{version}/{name}', 'digest': f'sha256:{digest}'},
            {'name': name + '.sha256', 'browser_download_url': f'https://github.com/Zenshi-dev/zenshi/releases/download/v{version}/{name}.sha256', 'digest': 'sha256:' + hashlib.sha256(checksum).hexdigest()}]}
        (self.root / 'asset').write_bytes(raw)
        (self.root / 'sum').write_bytes(checksum)
        self.save_meta()

    def save_meta(self):
        (self.root / 'release.json').write_text(json.dumps(self.meta))

    def desktop_release(self, version='0.1.23', digest=None, extra=None, plist_version=None, corrupt=False):
        name = f'Zenshi-{version}-arm64-mac.zip'
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            archive.writestr('Zenshi.app/Contents/Info.plist', plistlib.dumps({
                'CFBundleShortVersionString': plist_version or version,
                'CFBundleIdentifier': 'dev.zenshi.desktop', 'CFBundleExecutable': 'Zenshi'}))
            archive.writestr('Zenshi.app/Contents/MacOS/Zenshi', b'fixture executable')
            for member, content in (extra or []):
                archive.writestr(member, content)
        raw = data.getvalue()
        if corrupt:
            raw = raw.replace(b'fixture executable', b'broken! executable')
        actual = hashlib.sha256(raw).hexdigest()
        declared = digest if digest is not None else actual
        self.meta = {'tag_name': f'v{version}', 'draft': False, 'prerelease': False, 'assets': [
            {'name': name, 'browser_download_url': f'https://github.com/Zenshi-dev/zenshi/releases/download/v{version}/{name}',
             'digest': 'sha256:' + declared}]}
        (self.root / 'asset').write_bytes(raw)
        self.save_meta()


    def run_update(self, *args):
        return subprocess.run(['python3', '-B', str(self.root / 'scripts/update.sh'), *args], env=dict(self.env, ORIGINAL_HOME=os.environ.get('HOME', '')), capture_output=True, text=True)

    def test_desktop_preflight_only_reports_new_zip_without_download(self):
        self.release('0.1.23')
        for version, expected in [(None, ''), ('0.1.22', ''), ('0.1.23', '0.1.23')]:
            if version:
                self.desktop_release(version, None if expected else '05e754aadff0268ef777bf2de91f5a93477dfa8ff2031a59ae7333b1647a098b')
            result = self.run_update('--gh', '--desktop', '--check-new')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), expected)
            self.assertFalse((self.root / 'requests').exists())
            self.assertFalse((self.root / 'checks').exists())
        self.desktop_release('0.1.22', '0' * 64)
        self.assertNotEqual(self.run_update('--gh', '--desktop', '--check-new').returncode, 0)

    def test_desktop_invalid_zip_preserves_cask(self):
        link = zipfile.ZipInfo('Zenshi.app/Contents/escape')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for kwargs in [
            {'plist_version': '0.1.22'}, {'corrupt': True},
            {'extra': [('../escape', b'bad')]}, {'extra': [('/absolute', b'bad')]},
            {'extra': [('Zenshi.app/Contents/../escape', b'bad')]},
            {'extra': [('Zenshi.app/Contents/escape\\\\file', b'bad')]},
            {'extra': [(link, '../../../escape')]},
        ]:
            with self.subTest(kwargs=kwargs):
                self.desktop_release(**kwargs)
                cask = self.root / 'Casks/zenshi-desktop.rb'
                before = cask.read_bytes()
                result = self.run_update('--gh', '--desktop')
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertEqual(cask.read_bytes(), before)

    def test_desktop_rejects_escape_through_symlink_chain(self):
        links = []
        for name, target in [('Zenshi.app/Contents/root', '..'),
                             ('Zenshi.app/Contents/escape', 'root/../outside')]:
            link = zipfile.ZipInfo(name)
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            links.append((link, target))
        self.desktop_release(extra=links)
        before = (self.root / 'Casks/zenshi-desktop.rb').read_bytes()
        result = self.run_update('--gh', '--desktop')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / 'Casks/zenshi-desktop.rb').read_bytes(), before)

    def test_desktop_upgrade_validates_download_and_dry_run(self):
        self.desktop_release()
        result = self.run_update('--gh', '--desktop', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Version: 0.1.22 -> 0.1.23', result.stdout)
        self.assertIn('SHA256 verified', result.stdout)
        self.assertEqual((self.root / 'Casks/zenshi-desktop.rb').read_text().splitlines()[1], '  version "0.1.22"')
        result = self.run_update('--gh', '--desktop')
        self.assertEqual(result.returncode, 0, result.stderr)
        cask = (self.root / 'Casks/zenshi-desktop.rb').read_text()
        self.assertIn('version "0.1.23"', cask)
        self.assertIn('cask "zenshi-desktop"', cask)
        self.assertIn('arm64-mac.zip', cask)
        self.assertNotIn('disable!', cask)
        asset_url = 'https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.23/Zenshi-0.1.23-arm64-mac.zip'
        self.assertEqual((self.root / 'requests').read_text().splitlines(), [asset_url, asset_url])
        self.assertFalse((self.root / 'checks').exists())

    def test_desktop_same_version_checks_metadata_without_downloading(self):
        self.desktop_release('0.1.22', '05e754aadff0268ef777bf2de91f5a93477dfa8ff2031a59ae7333b1647a098b')
        result = self.run_update('--gh', '--desktop')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / 'requests').exists())
        self.assertFalse((self.root / 'checks').exists())

    def test_desktop_rejects_digest_mismatch_and_preserves_cask(self):
        self.desktop_release(digest='0' * 64)
        before = (self.root / 'Casks/zenshi-desktop.rb').read_bytes()
        result = self.run_update('--gh', '--desktop')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / 'Casks/zenshi-desktop.rb').read_bytes(), before)

    def test_desktop_download_failure_does_not_write(self):
        self.desktop_release()
        before = (self.root / 'Casks/zenshi-desktop.rb').read_bytes()
        (self.root / 'fail').write_text('22 Zenshi-0.1.23-arm64-mac.zip not found')
        result = self.run_update('--gh', '--desktop')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / 'Casks/zenshi-desktop.rb').read_bytes(), before)


    def test_desktop_rejects_same_version_digest_drift(self):
        self.desktop_release('0.1.22', '0' * 64)
        before = (self.root / 'Casks/zenshi-desktop.rb').read_bytes()
        result = self.run_update('--gh', '--desktop')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'requests').exists())
        self.assertEqual((self.root / 'Casks/zenshi-desktop.rb').read_bytes(), before)

    def test_desktop_rejects_downgrade_without_download(self):
        self.desktop_release('0.1.21')
        before = (self.root / 'Casks/zenshi-desktop.rb').read_bytes()
        result = self.run_update('--gh', '--desktop')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'requests').exists())
        self.assertEqual((self.root / 'Casks/zenshi-desktop.rb').read_bytes(), before)

    def test_desktop_accepts_safe_framework_symlink(self):
        link = zipfile.ZipInfo('Zenshi.app/Contents/Frameworks/Current')
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        self.desktop_release(extra=[(link, 'Versions/A')])
        result = self.run_update('--desktop')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_desktop_local_mode_is_removed(self):
        self.assertNotEqual(self.run_update('--desktop-local').returncode, 0)
        self.assertFalse((self.root / 'Casks/zenshi-desktop-local.rb').exists())

    def test_force_refresh_requires_desktop(self):
        self.assertNotEqual(self.run_update('--force-refresh').returncode, 0)

    def test_force_refresh_emits_unchanged_version_for_manual_publish(self):
        self.desktop_release('0.1.22', '05e754aadff0268ef777bf2de91f5a93477dfa8ff2031a59ae7333b1647a098b')
        normal = self.run_update('--gh', '--desktop', '--check-new')
        self.assertEqual(normal.returncode, 0, normal.stderr)
        self.assertEqual(normal.stdout.strip(), '')
        forced = self.run_update('--gh', '--desktop', '--check-new', '--force-refresh')
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertEqual(forced.stdout.strip(), '0.1.22')
        self.assertFalse((self.root / 'requests').exists())

    def test_workflow_exposes_manual_version_and_force_inputs(self):
        workflow = (Path(__file__).resolve().parents[1] / '.github/workflows/update.yml').read_text()
        dispatch = workflow.split('  workflow_dispatch:' + chr(10), 1)[1].split(chr(10) + 'permissions:', 1)[0]
        self.assertIn('version:', dispatch)
        self.assertIn('force:', dispatch)
        self.assertIn('--force-refresh', workflow)

    def test_desktop_missing_zip_is_only_ignored_by_metadata_check(self):
        self.desktop_release()
        self.meta['assets'][0]['name'] = 'Zenshi-0.1.23-arm64.dmg'
        self.save_meta()
        result = self.run_update('--gh', '--desktop', '--check-new')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        self.assertNotEqual(self.run_update('--gh', '--desktop').returncode, 0)
        self.assertFalse((self.root / 'requests').exists())

    def test_create_idempotent_dry_run_and_upgrade(self):
        result = self.run_update('--version', 'v0.1.15', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('SHA256 verified', result.stdout)
        self.assertIn('Version: (none) -> 0.1.15', result.stdout)
        self.assertIn('+  url "https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.15/zenshi-sidecar-0.1.15.tar.gz"', result.stdout)
        self.assertFalse(self.formula.exists())
        result = self.run_update('--version', '0.1.15')
        self.assertIn('Updated Formula/zenshi.rb', result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr)
        original = self.formula.stat().st_mtime_ns
        self.assertEqual(self.run_update().returncode, 0)
        result = self.run_update('--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Dry run: Formula/zenshi.rb is already up to date', result.stdout)
        self.assertIn('Version: 0.1.15 -> 0.1.15', result.stdout)
        self.assertIn(self.meta['assets'][0]['digest'][7:], result.stdout)
        self.assertEqual(original, self.formula.stat().st_mtime_ns)
        self.release('0.1.16')
        self.assertEqual(self.run_update().returncode, 0)
        self.assertIn('url "https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.16/zenshi-sidecar-0.1.16.tar.gz"', self.formula.read_text())

    def test_static_verification_does_not_execute_entry_but_writes(self):
        self.release(script='process.exit(7)')
        result = self.run_update('--verify-only-static')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Updated Formula/zenshi.rb', result.stdout)
        self.assertIn('0.1.15', self.formula.read_text())

    def test_static_verification_still_rejects_bad_integrity_and_entry(self):
        self.release()
        self.meta['assets'][0]['digest'] = 'sha256:' + '0' * 64
        self.save_meta()
        self.assertNotEqual(self.run_update('--verify-only-static').returncode, 0)
        self.assertFalse(self.formula.exists())

        self.release(executable=False)
        self.assertNotEqual(self.run_update('--verify-only-static').returncode, 0)
        self.assertFalse(self.formula.exists())
        self.release(shebang=False)
        self.assertNotEqual(self.run_update('--verify-only-static').returncode, 0)
        self.assertFalse(self.formula.exists())

    def test_default_verification_executes_plugin_list(self):
        self.release(script='console.log(' + json.dumps(PLUGIN_LIST.rstrip('\n')) + ');')
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Updated Formula/zenshi.rb', result.stdout)

    def test_rejects_bad_release_inputs(self):
        for field, value in [('draft', True), ('prerelease', True), ('tag_name', 'v0.1.15-beta'), ('assets', [])]:
            with self.subTest(field=field):
                self.release()
                self.meta[field] = value
                self.save_meta()
                self.assertNotEqual(self.run_update().returncode, 0)
                self.assertFalse(self.formula.exists())

    def test_rejects_integrity_url_duplicates_and_missing_digest(self):
        for kind in ['digest', 'checksum', 'url', 'duplicate', 'missing', 'corrupt']:
            with self.subTest(kind=kind):
                self.release()
                if kind == 'digest': self.meta['assets'][0]['digest'] = 'sha256:' + '0' * 64
                if kind == 'checksum': (self.root / 'sum').write_text('0' * 64)
                if kind == 'url': self.meta['assets'][0]['browser_download_url'] += '?evil=1'
                if kind == 'duplicate': self.meta['assets'].append(self.meta['assets'][0])
                if kind == 'missing': self.meta['assets'][0].pop('digest')
                if kind == 'corrupt': (self.root / 'asset').write_bytes(b'bad archive')
                self.save_meta()
                self.assertNotEqual(self.run_update().returncode, 0)
                self.assertFalse(self.formula.exists())

    def test_failed_cli_and_unsafe_tar_do_not_write(self):
        for kwargs in [{'script': 'process.exit(7)'}, {'extra': {'../escape': b'x'}}, {'extra': {'./desktop/app': b'x'}}]:
            self.release(**kwargs)
            self.assertNotEqual(self.run_update().returncode, 0)
            self.assertFalse(self.formula.exists())

    def test_dry_run_without_formula_directory_does_not_write(self):
        self.formula.parent.rmdir()
        before = {str(path.relative_to(self.root)): path.read_bytes()
                  for path in self.root.rglob('*') if path.is_file()}
        result = self.run_update('--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.formula.parent.exists())
        after = {str(path.relative_to(self.root)): path.read_bytes()
                 for path in self.root.rglob('*') if path.is_file() and path.name != 'requests'}
        self.assertEqual(before, after)

    def test_template_lock_is_released_when_holder_is_killed(self):
        holder = subprocess.Popen(['python3', '-c', '''import fcntl,sys,time
with open(sys.argv[1]) as handle:
    fcntl.flock(handle, fcntl.LOCK_EX)
    print('locked', flush=True)
    time.sleep(60)
''', str(self.root / 'scripts/zenshi.rb.in')], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), 'locked')
            result = self.run_update()
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(self.formula.exists())
        finally:
            holder.kill()
            holder.wait(timeout=5)
            holder.stdout.close()
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.formula.parent / '.zenshi.rb.lock').exists())

    def test_cli_requires_executable_node_entry_and_formula_output(self):
        for kwargs in [{'executable': False}, {'shebang': False},
                       {'script': "console.log('No plugins installed')"}, {'script': ''}]:
            with self.subTest(kwargs=kwargs):
                self.release(**kwargs)
                result = self.run_update()
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.formula.exists())

    def test_cli_environment_does_not_inherit_credentials_or_node_options(self):
        self.env.update(GITHUB_TOKEN='simulated-secret', AWS_SECRET_ACCESS_KEY='simulated-secret',
                        ZENSHI_TEST_SECRET='simulated-secret',
                        NODE_OPTIONS='--require=/missing/simulated-secret.cjs')
        self.release(script='''import fs from 'node:fs';
const allowed = new Set(['PATH', 'HOME', 'CI', 'NO_COLOR', 'XDG_CONFIG_HOME',
  'XDG_CACHE_HOME', 'XDG_DATA_HOME', 'TMPDIR', 'TMP', 'TEMP', '__CF_USER_TEXT_ENCODING']);
if (Object.keys(process.env).some(key => !allowed.has(key))) process.exit(8);
if (!fs.statSync(process.env.HOME).isDirectory() || process.cwd() !== fs.realpathSync(process.env.HOME)) process.exit(9);
if (!process.env.TMPDIR.startsWith(process.env.HOME + '/')) process.exit(10);
fs.writeFileSync(process.env.HOME + '/probe', 'temporary');
console.log('No CLI-installed plugins yet. Try: zenshi plugin discover');''')
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('simulated-secret', result.stdout + result.stderr)

    def test_download_and_checksum_failures_preserve_old_formula(self):
        self.assertEqual(self.run_update().returncode, 0)
        original = self.formula.read_bytes()
        for kind in ['interrupt', 'wrong_hash', 'wrong_name']:
            with self.subTest(kind=kind):
                self.release('0.1.16')
                if kind == 'interrupt':
                    (self.root / 'interrupt').touch()
                else:
                    checksum = (self.root / 'sum').read_bytes()
                    checksum = (b'0' * 64 + checksum[64:] if kind == 'wrong_hash'
                                else checksum.replace(b'0.1.16.tar.gz', b'0.1.99.tar.gz'))
                    (self.root / 'sum').write_bytes(checksum)
                    self.meta['assets'][1]['digest'] = 'sha256:' + hashlib.sha256(checksum).hexdigest()
                    self.save_meta()
                result = self.run_update()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.formula.read_bytes(), original)
                (self.root / 'interrupt').unlink(missing_ok=True)

    def test_existing_formula_is_protected(self):
        self.assertEqual(self.run_update().returncode, 0)
        original = self.formula.read_bytes()
        for version in ['0.1.14', '0.1.15']:
            self.release(version, script="console.log('changed')")
            self.assertNotEqual(self.run_update().returncode, 0)
            self.assertEqual(self.formula.read_bytes(), original)
        self.release('0.1.16')
        self.formula.write_bytes(original + b'# manual\n')
        self.assertNotEqual(self.run_update().returncode, 0)
        self.assertEqual(self.formula.read_bytes(), original + b'# manual\n')

    def test_network_api_errors_bad_version_and_requested_mismatch(self):
        for payload in [{'message': 'API rate limit exceeded'}, None]:
            (self.root / 'release.json').write_text(json.dumps(payload))
            self.assertNotEqual(self.run_update().returncode, 0)
        self.release()
        (self.root / 'fail').write_text('22 api.github.com request failed')
        self.assertNotEqual(self.run_update().returncode, 0)
        (self.root / 'fail').unlink()
        for version in ['0.1.15-beta', '../x', 'v0.1.14', '01.1.15']:
            self.assertNotEqual(self.run_update('--version', version).returncode, 0)
        self.assertFalse(self.formula.exists())

    def test_disables_implicit_curlrc(self):
        (self.root / 'require-q').touch()
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_api_http_failures_offer_guidance_without_hiding_curl_errors(self):
        for code, target, message, guidance in [
            (22, 'api.github.com', 'The requested URL returned error: 403', True),
            (22, 'api.github.com', 'The requested URL returned error: 404', True),
            (6, 'api.github.com', 'Could not resolve host', False),
            (22, '/releases/download/', 'The requested URL returned error: 404', False),
        ]:
            with self.subTest(code=code, target=target, message=message):
                (self.root / 'fail').write_text(f'{code} {target} {message}')
                (self.root / 'requests').unlink(missing_ok=True)
                result = self.run_update()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f'curl: ({code}) {message}', result.stderr)
                self.assertEqual('check the release tag and API rate limits' in result.stderr, guidance)
                if guidance:
                    self.assertIn('if rate-limited, wait for the quota to reset before retrying', result.stderr)
                self.assertEqual(len((self.root / 'requests').read_text().splitlines()),
                                 2 if target == '/releases/download/' else 1)
                self.assertFalse(self.formula.exists())

    def test_invalid_ruby_does_not_write(self):
        (self.root / 'scripts/zenshi.rb.in').write_text(TEMPLATE + 'invalid {{{\n')
        self.assertNotEqual(self.run_update().returncode, 0)
        self.assertFalse(self.formula.exists())

    def test_concurrent_edit_is_not_overwritten(self):
        self.assertEqual(self.run_update().returncode, 0)
        self.release('0.1.16')
        (self.root / 'mutate').touch()
        self.assertNotEqual(self.run_update().returncode, 0)
        self.assertEqual(self.formula.read_text(), '# concurrent edit\n')

    def test_corrupt_tar_with_valid_digests_and_malformed_json(self):
        (self.root / 'release.json').write_text('{')
        self.assertNotEqual(self.run_update().returncode, 0)
        self.release()
        raw = b'not a tar archive'
        (self.root / 'asset').write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        checksum = (digest + '  zenshi-sidecar-0.1.15.tar.gz\n').encode()
        (self.root / 'sum').write_bytes(checksum)
        self.meta['assets'][0]['digest'] = 'sha256:' + digest
        self.meta['assets'][1]['digest'] = 'sha256:' + hashlib.sha256(checksum).hexdigest()
        self.save_meta()
        self.assertNotEqual(self.run_update().returncode, 0)
        self.assertFalse(self.formula.exists())

    def test_gh_latest_and_version_endpoints_only_replace_metadata_fetch(self):
        for args, endpoint in [((), 'latest'), (('--version', '0.1.15'), 'tags/v0.1.15'),
                               (('--version', 'v0.1.15'), 'tags/v0.1.15')]:
            with self.subTest(args=args):
                (self.root / 'requests').unlink(missing_ok=True)
                (self.root / 'gh-requests').unlink(missing_ok=True)
                result = self.run_update('--gh', *args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(self.formula.exists())
                self.assertEqual((self.root / 'gh-requests').read_text().splitlines(), [json.dumps(
                    ['api', '--hostname', 'github.com', 'repos/Zenshi-dev/zenshi/releases/' + endpoint])])
                self.assertEqual((self.root / 'requests').read_text().splitlines(),
                                 [asset['browser_download_url'] for asset in self.meta['assets']])

    def test_gh_failures_do_not_retry_fallback_or_write(self):
        self.assertEqual(self.run_update().returncode, 0)
        before, mtime = self.formula.read_bytes(), self.formula.stat().st_mtime_ns
        for failure in ['command', 'json', 'prerelease', 'tag']:
            with self.subTest(failure=failure):
                self.release()
                (self.root / 'gh-fail').unlink(missing_ok=True)
                (self.root / 'requests').unlink(missing_ok=True)
                (self.root / 'gh-requests').unlink(missing_ok=True)
                if failure == 'command':
                    (self.root / 'gh-fail').touch()
                elif failure == 'json':
                    (self.root / 'release.json').write_text('{broken')
                else:
                    self.meta['prerelease' if failure == 'prerelease' else 'tag_name'] = (
                        True if failure == 'prerelease' else 'v0.1.16')
                    self.save_meta()
                result = self.run_update('--gh', '--version', '0.1.15')
                self.assertNotEqual(result.returncode, 0)
                if failure == 'command':
                    self.assertIn('gh: release request failed', result.stderr)
                self.assertEqual(len((self.root / 'gh-requests').read_text().splitlines()), 1)
                self.assertFalse((self.root / 'requests').exists())
                self.assertEqual(self.formula.read_bytes(), before)
                self.assertEqual(self.formula.stat().st_mtime_ns, mtime)

    def test_gh_metadata_request_has_timeout(self):
        script = runpy.run_path(str(self.root / 'scripts/update.sh'))
        with mock.patch('sys.argv', ['update.sh', '--gh']), mock.patch(
                'subprocess.run', side_effect=subprocess.TimeoutExpired('gh', 130)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                script['main']()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.kwargs['timeout'], 130)
        self.assertFalse(self.formula.exists())

    def test_help_and_api_endpoints(self):
        self.assertEqual(self.run_update('--help').returncode, 0)
        self.assertFalse((self.root / 'requests').exists())
        self.assertEqual(self.run_update('--version', 'v0.1.15').returncode, 0)
        self.assertIn('/releases/tags/v0.1.15', (self.root / 'requests').read_text())
        self.assertEqual(self.run_update().returncode, 0)
        self.assertIn('https://api.github.com/repos/Zenshi-dev/zenshi/releases/latest', (self.root / 'requests').read_text())

    def test_local_version_desktop_allows_downgrade_and_keeps_default_guard(self):
        self.desktop_release('0.1.21')
        guard = self.run_update('--gh', '--desktop', '--version', '0.1.21')
        self.assertNotEqual(guard.returncode, 0)
        self.assertIn('Refusing a release downgrade', guard.stderr)
        self.assertIn('version "0.1.22"', (self.root / 'Casks/zenshi-desktop.rb').read_text())

        result = self.run_update('--gh', '--desktop', '--local-version', '0.1.21')
        self.assertEqual(result.returncode, 0, result.stderr)
        cask = (self.root / 'Casks/zenshi-desktop.rb').read_text()
        self.assertIn('version "0.1.21"', cask)
        self.assertNotEqual(result.stdout.find('Local install'), -1)

    def test_local_version_writes_to_target_tap_dir_with_helper_scripts(self):
        (self.root / 'scripts/prepare-local.py').write_text('# prepare fixture\n')
        (self.root / 'scripts/local-notice.py').write_text('# notice fixture\n')
        self.desktop_release('0.1.19')
        target_tap = self.root / 'pin-tap'
        (target_tap / 'Casks').mkdir(parents=True)
        result = self.run_update('--gh', '--desktop', '--local-version', 'v0.1.19', '--tap-dir', str(target_tap))
        self.assertEqual(result.returncode, 0, result.stderr)
        target_cask = target_tap / 'Casks/zenshi-desktop.rb'
        self.assertTrue(target_cask.is_file())
        self.assertIn('version "0.1.19"', target_cask.read_text())
        self.assertEqual((target_tap / 'scripts/prepare-local.py').read_text(), '# prepare fixture\n')
        self.assertTrue((target_tap / 'scripts/local-notice.py').is_file())
        self.assertIn('version "0.1.22"', (self.root / 'Casks/zenshi-desktop.rb').read_text())

    def test_local_version_formula_allows_downgrade_in_target_tap_dir(self):
        self.release('0.1.15')
        target_tap = self.root / 'formula-pin-tap'
        (target_tap / 'Formula').mkdir(parents=True)
        self.formula.write_text(TEMPLATE.replace('@VERSION@', '0.1.20').replace('@SHA256@', 'a' * 64))
        result = self.run_update('--gh', '--local-version', '0.1.15', '--tap-dir', str(target_tap))
        self.assertEqual(result.returncode, 0, result.stderr)
        target_formula = (target_tap / 'Formula/zenshi.rb').read_text()
        self.assertIn('v0.1.15/', target_formula)
        self.assertRegex(target_formula, r'sha256 "[0-9a-f]{64}"')
        self.assertIn('v0.1.20/', self.formula.read_text())

    def test_local_version_preserves_sha_check_and_rejects_bad_options(self):
        self.desktop_release('0.1.20', digest='0' * 64)
        bad_digest = self.run_update('--gh', '--desktop', '--local-version', '0.1.20')
        self.assertNotEqual(bad_digest.returncode, 0)
        self.assertIn('API digest mismatch', bad_digest.stderr)
        self.assertIn('version "0.1.22"', (self.root / 'Casks/zenshi-desktop.rb').read_text())

        target_tap = self.root / 'opt-tap'
        target_tap.mkdir()
        for args in (
            ['--desktop', '--local-version', '0.1.20', '--check-new'],
            ['--desktop', '--local-version', '0.1.20', '--force-refresh'],
            ['--local-version', '0.1.20', '--verify-only-static'],
            ['--local-version', '1.2'],
            ['--local-version', '0.1.20', '--tap-dir', str(self.root / 'does-not-exist')],
            ['--tap-dir', str(target_tap)],
        ):
            r = self.run_update(*args)
            self.assertNotEqual(r.returncode, 0, f'should fail: {args}')
        self.assertFalse((target_tap / 'Formula/zenshi.rb').exists())


if __name__ == '__main__':
    unittest.main()
