import hashlib
import io
import plistlib
import shlex
from pathlib import Path
from unittest import mock
import runpy
import unittest
import os
import shutil
import subprocess
import zipfile

import test_update

ROOT = Path(__file__).resolve().parents[1]


class LocalCaskTests(unittest.TestCase):
    release = test_update.UpdateTests.release
    save_meta = test_update.UpdateTests.save_meta
    run_update = test_update.UpdateTests.run_update

    def setUp(self):
        test_update.UpdateTests.setUp(self)
        self.template = (ROOT / 'scripts/zenshi-desktop-local.rb.in').read_text()
        (self.root / 'scripts/zenshi-desktop-local.rb.in').write_text(self.template)
        self.cask = self.root / 'Casks/zenshi-desktop-local.rb'
        self.cask.write_text(self.template.replace('@VERSION@', '0.1.23').replace('@SHA256@', 'a' * 64))
        self.public = (self.root / 'Casks/zenshi-desktop.rb').read_bytes()
        self.local_release()

    def local_release(self, version='0.1.24', app_version=None):
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as archive:
            archive.writestr('Zenshi.app/Contents/Info.plist', plistlib.dumps({
                'CFBundleShortVersionString': app_version or version}))
        raw = data.getvalue()
        name = f'Zenshi-{version}-arm64-mac.zip'
        self.meta = {'tag_name': f'v{version}', 'draft': False, 'prerelease': False, 'assets': [{
            'name': name,
            'browser_download_url': f'https://github.com/Zenshi-dev/zenshi/releases/download/v{version}/{name}',
            'digest': 'sha256:' + hashlib.sha256(raw).hexdigest()}]}
        (self.root / 'asset').write_bytes(raw)
        self.save_meta()

    def test_opt_in_updates_only_local_cask(self):
        result = self.run_update('--desktop-local', '--version', 'v0.1.24')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('version "0.1.24"', self.cask.read_text())
        self.assertEqual((self.root / 'Casks/zenshi-desktop.rb').read_bytes(), self.public)
        self.assertFalse((self.root / 'checks').exists())

    def test_check_new_and_dry_run_do_not_write(self):
        before = self.cask.read_bytes()
        result = self.run_update('--desktop-local', '--check-new')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '0.1.24')
        result = self.run_update('--desktop-local', '--dry-run')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cask.read_bytes(), before)

    def test_bad_hash_or_version_preserves_cask(self):
        before = self.cask.read_bytes()
        self.meta['assets'][0]['digest'] = 'sha256:' + '0' * 64
        self.save_meta()
        self.assertNotEqual(self.run_update('--desktop-local').returncode, 0)
        self.local_release(app_version='0.1.25')
        self.assertNotEqual(self.run_update('--desktop-local').returncode, 0)
        self.assertEqual(self.cask.read_bytes(), before)

    def test_modes_are_mutually_exclusive(self):
        self.assertNotEqual(self.run_update('--desktop', '--desktop-local').returncode, 0)

    def test_public_cask_uses_zip_and_three_tier_hooks(self):
        template = (ROOT / 'scripts/zenshi-desktop.rb.in').read_text()
        cask = (ROOT / 'Casks/zenshi-desktop.rb').read_text()
        self.assertEqual(cask, template.replace('@VERSION@', '0.1.43').replace('@SHA256@', '94ec9b57fea1f972f63fa9690a3adf9a4b672b4a07fdbc616a035eb2b2621848'))
        for content in (template, cask):
            self.assertIn('cask "zenshi-desktop"', content)
            self.assertIn('Zenshi-#{version}-arm64-mac.zip', content)
            self.assertNotIn('.dmg', content)
            self.assertNotIn('disable!', content)
            self.assertNotIn('conflicts_with cask:', content)
            self.assertIn('auto_updates false', content)
            self.assertIn('self.cask.tap.path.join("scripts/prepare-local.py")', content)
            self.assertIn('self.cask.tap.path.join("scripts/local-notice.py")', content)
            self.assertIn('preflight_steps do', content)
            self.assertIn('postflight_steps do', content)
            self.assertIn('args: [prepare_script, staged_app, release_version]', content)
            self.assertIn('args: [local_notice_script, install_mode_marker, installed_app]', content)
            self.assertIn('tap_name = self.cask.tap.name', content)
            self.assertIn('--desktop && HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask #{tap_name}/zenshi-desktop', content)
            self.assertNotIn('--desktop-local', content)
            self.assertEqual(content.count('must_succeed: true'), 2)

    def test_cask_uses_tap_preflight_and_disables_auto_updates(self):
        cask = (ROOT / 'Casks/zenshi-desktop-local.rb').read_text()
        self.assertIn('auto_updates false', cask)
        self.assertIn('conflicts_with cask: "zenshi-desktop"', cask)
        self.assertIn('self.cask.tap.path.join("scripts/prepare-local.py")', cask)
        self.assertIn('staged_path.join("Zenshi.app")', cask)
        self.assertIn('must_succeed: true', cask)
        self.assertIn('brew upgrade --cask #{self.cask.tap.name}/zenshi-desktop-local', cask)
        self.assertNotIn('In-app automatic updates are disabled', cask)
    def test_postflight_notice_is_always_printed_and_uses_installed_app_path(self):
        script = (ROOT / 'scripts/local-notice.py').resolve()
        staged = self.root / 'stage'
        staged.mkdir()
        app = self.root / 'Applications with space' / 'Zenshi.app'
        cask = (ROOT / 'Casks/zenshi-desktop-local.rb').read_text()
        self.assertIn('postflight_steps do', cask)
        self.assertIn('print_stdout: true', cask)
        for mode in ('upstream', 'patched', 'manual'):
            (staged / '.zenshi-install-mode').write_text(mode + '\n')
            result = subprocess.run(['/usr/bin/python3', str(script), str(staged / '.zenshi-install-mode'), str(app)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            if mode == 'manual':
                self.assertIn('补丁未生效', result.stdout)
                self.assertIn('未自动临时签名', result.stdout)
                self.assertIn('是否签名由你决定', result.stdout)
                self.assertIn('退出应用', result.stdout)
                self.assertIn('每次升级', result.stdout)
                self.assertIn('重新执行上述签名和验证命令', result.stdout)
                self.assertIn('/usr/bin/codesign --force --deep --sign - --preserve-metadata=entitlements', result.stdout)
                self.assertIn('/usr/bin/codesign --verify --deep --strict', result.stdout)
                self.assertNotIn('sudo ', result.stdout)
                self.assertNotIn('xattr', result.stdout)
                commands = [shlex.split(line) for line in result.stdout.splitlines()
                            if line.startswith('/usr/bin/codesign ')]
                self.assertEqual(commands[0][-1], str(app))
                self.assertEqual(commands[1][-1], str(app))
            else:
                self.assertNotIn('/usr/bin/codesign --force', result.stdout)
                self.assertNotIn('补丁未生效', result.stdout)
                if mode == 'patched':
                    self.assertIn('Homebrew 更新', result.stdout)
                else:
                    self.assertNotIn('Homebrew 更新', result.stdout)


    def test_local_zip_fetch_uses_900_second_timeout(self):
        script = runpy.run_path(str(ROOT / 'scripts/update.sh'))
        with mock.patch.object(script['subprocess'], 'run', return_value=mock.Mock(stdout=b'zip')) as run:
            self.assertEqual(script['fetch']('https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.24/Zenshi-0.1.24-arm64-mac.zip',
                                            timeout=900), b'zip')
        args = run.call_args.args[0]
        self.assertEqual(args[args.index('--max-time') + 1], '900')
        self.assertEqual(run.call_args.kwargs['timeout'], 910)

    @unittest.skipUnless(shutil.which('brew'), 'Homebrew is not available')
    def test_real_homebrew_dsl_read_only(self):
        code = r'''
require "cask/cask_loader"
root = Pathname.new(ARGV.fetch(0))
tap = Tap.fetch("local/zenshi-personal")
tap.define_singleton_method(:path) { root }
[["zenshi-desktop-local", "0.1.24"], ["zenshi-desktop", "0.1.43"]].each do |token, version|
  c = Cask::CaskLoader.from_content((root/"Casks/#{token}.rb").read, tap: tap)
  raise "wrong version" unless c.version.to_s == version
  raise "auto updates enabled" unless c.auto_updates == false
  raise "wrong tap in caveats" unless c.caveats.include?("brew --repository local/zenshi-personal")
  steps = c.artifacts.find { |a| a.is_a?(Cask::Artifact::PreflightSteps) }.steps
  step = steps.fetch(0)
  raise "wrong command" unless step.fetch("command").fetch("path") == "/usr/bin/python3"
  raise "wrong prepare script" unless step.fetch("args").fetch(0) == (root/"scripts/prepare-local.py").to_s
  raise "wrong staged app" unless step.fetch("args").fetch(1).end_with?("/#{version}/Zenshi.app")
  raise "wrong version argument" unless step.fetch("args").fetch(2) == version
  raise "failure ignored" if step["allow_failure"]
  notice = c.artifacts.find { |a| a.is_a?(Cask::Artifact::PostflightSteps) }.steps.fetch(0)
  raise "wrong notice script" unless notice.fetch("args").fetch(0) == (root/"scripts/local-notice.py").to_s
  raise "notice failure ignored" if notice["allow_failure"]
end
'''
        result = subprocess.run(['brew', 'ruby', '-e', code, str(ROOT)], capture_output=True, text=True,
                                env=dict(os.environ, HOMEBREW_NO_AUTO_UPDATE='1', HOMEBREW_NO_INSTALL_FROM_API='1'),
                                timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
