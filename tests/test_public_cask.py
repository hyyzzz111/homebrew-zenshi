import os
import re
import runpy
import shlex
import shutil
import subprocess
import unittest
from unittest import mock
from pathlib import Path

import test_update

ROOT = Path(__file__).resolve().parents[1]


class PublicCaskTests(unittest.TestCase):
    release = test_update.UpdateTests.release
    save_meta = test_update.UpdateTests.save_meta
    run_update = test_update.UpdateTests.run_update

    def setUp(self):
        test_update.UpdateTests.setUp(self)

    def test_repository_has_no_legacy_local_cask(self):
        self.assertFalse((ROOT / 'Casks/zenshi-desktop-local.rb').exists())
        self.assertFalse((ROOT / 'scripts/zenshi-desktop-local.rb.in').exists())

    def test_public_cask_uses_zip_and_three_tier_hooks(self):
        template = (ROOT / 'scripts/zenshi-desktop.rb.in').read_text()
        cask = (ROOT / 'Casks/zenshi-desktop.rb').read_text()
        self.assertIn('@VERSION@', template)
        self.assertIn('@SHA256@', template)
        match = re.fullmatch(r'cask "zenshi-desktop" do\n  version "([0-9]+\.[0-9]+\.[0-9]+)"\n  sha256 "([0-9a-f]{64})"\n.*', cask, flags=re.S)
        self.assertIsNotNone(match)
        self.assertEqual(cask, template.replace('@VERSION@', match.group(1)).replace('@SHA256@', match.group(2)))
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
            self.assertIn('tap_name = self.cask.tap.name', content)
            self.assertNotIn('--desktop-local', content)
            self.assertEqual(content.count('must_succeed: true'), 2)

    def test_livecheck_uninstall_and_safe_zap_stanzas(self):
        template = (ROOT / 'scripts/zenshi-desktop.rb.in').read_text()
        cask = (ROOT / 'Casks/zenshi-desktop.rb').read_text()
        for content in (template, cask):
            self.assertIn('livecheck do', content)
            self.assertIn('strategy :github_latest', content)
            livecheck_block = content.split('livecheck do', 1)[1].split('end', 1)[0]
            self.assertNotIn('throttle', livecheck_block)
            self.assertIn('uninstall quit: "dev.zenshi.desktop"', content)
            zap_block = content.split('zap trash: [', 1)[1].split(']', 1)[0]
            self.assertIn('~/Library/Application Support/Zenshi', zap_block)
            self.assertIn('~/Library/Preferences/dev.zenshi.desktop.plist', zap_block)
            self.assertIn('~/Library/Caches/dev.zenshi.desktop', zap_block)
            self.assertNotIn('~/.zenshi', zap_block)

    def test_lts_versioned_cask_template_is_comment_only_and_follows_conventions(self):
        example = ROOT / 'scripts/zenshi-desktop-lts.rb.example'
        self.assertTrue(example.is_file(), 'missing LTS reference template')
        raw_lines = example.read_text().splitlines()
        self.assertIn('LTS', '\n'.join(raw_lines))
        for line in raw_lines:
            if line.strip():
                self.assertTrue(line.lstrip().startswith('#'), f'line must stay commented out: {line}')
        # No active versioned Casks should be published while upstream has no LTS line.
        active_casks = sorted(p.name for p in (ROOT / 'Casks').glob('*.rb'))
        self.assertEqual(active_casks, ['zenshi-desktop.rb'])

        body = '\n'.join(l.lstrip()[1:].lstrip() if l.lstrip().startswith('#') else '' for l in raw_lines)
        self.assertIn('conflicts_with cask: "zenshi-desktop"', body)
        self.assertIn('strategy :github_latest', body)
        self.assertIn('uninstall quit: "dev.zenshi.desktop"', body)
        self.assertIn('auto_updates false', body)
        self.assertIn('zap trash: [', body)
        zap_block = body.split('zap trash: [', 1)[1].split(']', 1)[0]
        self.assertNotIn('~/.zenshi', zap_block)

    def test_postflight_notice_is_printed_and_quotes_installed_app_path(self):
        script = (ROOT / 'scripts/local-notice.py').resolve()
        staged = self.root / 'stage'
        staged.mkdir()
        app = self.root / 'Applications with space' / 'Zenshi.app'
        cask = (ROOT / 'Casks/zenshi-desktop.rb').read_text()
        self.assertIn('postflight_steps do', cask)
        self.assertIn('print_stdout: true', cask)
        for mode in ('upstream', 'patched', 'manual'):
            (staged / '.zenshi-install-mode').write_text(mode + '\n')
            result = subprocess.run(['/usr/bin/python3', str(script), str(staged / '.zenshi-install-mode'), str(app)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            if mode == 'manual':
                self.assertIn('补丁未生效', result.stdout)
                self.assertIn('是否签名由你决定', result.stdout)
                self.assertIn('退出应用', result.stdout)
                self.assertIn('应用内升级', result.stdout)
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

    def test_desktop_zip_fetch_uses_900_second_timeout(self):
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
tap = Tap.fetch("hyyzzz111/zenshi")
tap.define_singleton_method(:path) { root }
c = Cask::CaskLoader.from_content((root/"Casks/zenshi-desktop.rb").read, tap: tap)
raise "bad version" unless c.version.to_s.match?(/^\d+\.\d+\.\d+$/)
raise "auto updates enabled" unless c.auto_updates == false
raise "wrong tap in caveats" unless c.caveats.include?("brew upgrade --cask #{c.tap.name}/zenshi-desktop")
steps = c.artifacts.find { |a| a.is_a?(Cask::Artifact::PreflightSteps) }.steps
step = steps.fetch(0)
raise "wrong command" unless step.fetch("command").fetch("path") == "/usr/bin/python3"
raise "wrong prepare script" unless step.fetch("args").fetch(0) == (root/"scripts/prepare-local.py").to_s
raise "failure ignored" if step["allow_failure"]
notice = c.artifacts.find { |a| a.is_a?(Cask::Artifact::PostflightSteps) }.steps.fetch(0)
raise "wrong notice script" unless notice.fetch("args").fetch(0) == (root/"scripts/local-notice.py").to_s
raise "notice failure ignored" if notice["allow_failure"]
raise "livecheck strategy" unless c.livecheck.strategy.to_sym == :github_latest
kinds = c.artifacts.map(&:class).map(&:name)
raise "missing uninstall" unless kinds.include?("Cask::Artifact::Uninstall")
raise "missing zap" unless kinds.include?("Cask::Artifact::Zap")
'''
        result = subprocess.run(['brew', 'ruby', '-e', code, str(ROOT)], capture_output=True, text=True,
                                env=dict(os.environ, HOMEBREW_NO_AUTO_UPDATE='1', HOMEBREW_NO_INSTALL_FROM_API='1'),
                                timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
