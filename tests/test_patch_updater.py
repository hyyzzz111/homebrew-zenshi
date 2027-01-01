import importlib.util
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/patch-updater.py'


def load():
    spec = importlib.util.spec_from_file_location('patch_updater', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PatchUpdaterTests(unittest.TestCase):
    def test_upgrade_command_defaults_to_public_cask_and_allows_tap_override(self):
        with patch.dict(os.environ, {}, clear=True):
            module = load()
        self.assertEqual(module.TAP_REPOSITORY, 'homebrew-zenshi')
        self.assertEqual(module.TAP, module.TAP_OWNER + '/' + module.TAP_REPOSITORY.removeprefix('homebrew-'))
        self.assertEqual(module.COMMAND, '/usr/bin/python3 "$(brew --repository hyyzzz111/zenshi)/scripts/update.sh" --desktop && HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask hyyzzz111/zenshi/zenshi-desktop')
        with patch.dict(os.environ, {'ZENSHI_HOMEBREW_TAP': 'custom/tap'}):
            self.assertIn('brew --repository custom/tap', load().COMMAND)
        with patch.dict(os.environ, {'ZENSHI_HOMEBREW_TAP': 'invalid;tap'}):
            with self.assertRaises(ValueError):
                load()

    def test_update_methods_never_download_or_install(self):
        m = load()
        source = ('async checkForUpdates(){return this.state}'
                  'async downloadUpdate(){throw Error("download")}'
                  'async applyUpdateAndRestart(){throw Error("install")}'
                  'rollbackRuntime(){}')
        result = m.patch_main(source)
        self.assertIn('async checkForUpdates(){return this.state}', result)
        self.check_methods(result)

    def check_methods(self, source):
        start = source.index('async downloadUpdate(){')
        end = source.index('}rollbackRuntime(', start) + 1
        subprocess.run(['node', '-e', '''
const assert=require('assert');
const Updater=class {setState(s){return this.state={...this.state,...s};}
''' + source[start:end] + '''};
(async()=>{const u=new Updater;u.state={availableRelease:{version:'99'},status:'available'};
assert.equal((await u.downloadUpdate()).status,'available');
u.state={...u.state,status:'downloaded',downloadedPath:'/tmp/old'};
const r=await u.applyUpdateAndRestart();assert.equal(r.ok,false);assert.equal(r.restarting,false);
assert(r.message.includes('brew upgrade --cask hyyzzz111/zenshi/zenshi-desktop'));
u.state={status:'idle'};assert.equal((await u.downloadUpdate()).status,'idle');
})().catch(e=>{console.error(e);process.exit(1)});
'''], check=True, timeout=10)

    def test_settings_notice_retains_version_and_both_languages(self):
        m = load()
        source = 'zh?`发现新版本 v${next.availableRelease.version}`:`v${next.availableRelease.version} available`'
        result = m.patch_settings(source)
        subprocess.run(['node', '-e', '''
const assert=require('assert');const next={availableRelease:{version:'7.8.9'}};
for(const zh of [true,false]){const text=''' + result + ''';
assert(text.includes('--desktop && HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask hyyzzz111/zenshi/zenshi-desktop'));
assert(text.includes('brew --repository hyyzzz111/zenshi'));
}
'''], check=True, timeout=10)
        with self.assertRaises(ValueError):
            m.patch_settings(source + source)

    def test_unexpected_or_duplicate_structure_rejected(self):
        m = load()
        for source in ('', 'async downloadUpdate(){}async downloadUpdate(){}'):
            with self.assertRaises(ValueError):
                m.patch_main(source)
        with self.assertRaises(ValueError):
            m.patch_notification('unknown bundle')

        with self.assertRaises(ValueError):
            m.read_archive(b'not an archive')

    def test_settings_button_boundary_mismatch_rejected(self):
        m = load()
        source = ('onClick:()=>a,children:"updater.download",onClick:()=>b,className:"x",'
                  'onClick:()=>c,children:"updater.install",className:"y"')
        with self.assertRaises(ValueError):
            m.patch_settings_buttons(source)

    def test_settings_button_missing_copy_label_rejected(self):
        m = load()
        source = ('onClick:()=>a,children:"updater.download",className:"x",'
                  'onClick:()=>b,children:"updater.install",className:"y"')
        with self.assertRaises(ValueError):
            m.patch_settings_buttons(source)

    @unittest.skipUnless(os.environ.get('ZENSHI_UPDATER_TEST_APPS'), 'Set ZENSHI_UPDATER_TEST_APPS to upstream apps')
    def test_real_bundles(self):
        m = load()
        for original in map(Path, os.environ['ZENSHI_UPDATER_TEST_APPS'].split(os.pathsep)):
            with self.subTest(app=str(original)), tempfile.TemporaryDirectory() as tmp:
                app = Path(tmp) / 'Zenshi.app'
                resources = app / 'Contents/Resources'
                resources.mkdir(parents=True)
                shutil.copyfile(original / 'Contents/Info.plist', app / 'Contents/Info.plist')
                archive = resources / 'app.asar'
                shutil.copyfile(original / 'Contents/Resources/app.asar', archive)
                _, before = m.read_archive(archive.read_bytes())
                m.patch_app(app)
                _, after = m.read_archive(archive.read_bytes())
                changed = {name for name in before if before[name] != after[name]}
                self.assertEqual(len(changed), 4)
                self.assertEqual(set(before), set(after))
                source = before['out/main/index.js'].decode()
                result = after['out/main/index.js'].decode()
                start = source.index('async downloadUpdate(){')
                self.assertEqual(source[:start], result[:start])
                self.assertEqual(source[source.index('}rollbackRuntime(', start) + 1:], result[result.index('}rollbackRuntime(', start) + 1:])
                self.check_methods(result)
                settings = next(after[name].decode() for name in changed if '/SettingsView-' in name)
                self.assertNotIn('updater.download', settings)
                self.assertNotIn('updater.install', settings)
                self.assertIn('updater.check', settings)
                self.assertIn('复制升级命令', settings)
                self.assertIn('Copy upgrade command', settings)
                index = next(after[name].decode() for name in changed if '/index-' in name)
                self.assertNotIn('updater.download', index)
                self.assertNotIn('updater.install', index)
                self.assertIn('onDownloadUpdate', index)
                self.assertIn('onInstallUpdate', index)
                chat = next(after[name].decode() for name in changed if '/chat-canvas-' in name)
                self.assertIn('通过 Homebrew 更新 · 复制命令', chat)
                self.assertIn('brew --repository hyyzzz111/zenshi', chat)
                self.assertIn('HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask hyyzzz111/zenshi/zenshi-desktop', chat)
                self.assertIn('clipboard.writeText', chat)
                for name in changed:
                    subprocess.run(['node', '--input-type=module', '--check'], input=after[name], check=True, timeout=10)
                handlers = re.findall(r'onClick:\(\)=>\{void navigator\.clipboard\?\.writeText\(("(?:[^"\\]|\\.)*")\)\}', settings)
                self.assertEqual(len(handlers), 4)
                script = 'const assert=require("assert");let copied;const navigator={clipboard:{writeText:s=>copied=s}};'
                script += '\n'.join('new Function("navigator",' + json.dumps('return () => navigator.clipboard?.writeText(' + h + ')') + ')(navigator)();assert(copied.includes("HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask hyyzzz111/zenshi/zenshi-desktop"));' for h in handlers)
                subprocess.run(['node', '-e', script], check=True, timeout=10)
                for handler in ('onDownloadUpdate', 'onInstallUpdate'):
                    body = re.search(handler + r':\(\)=>\{(.*?)\}', index).group(1)
                    self.assertIn('navigator.clipboard?.writeText', body)
                    subprocess.run(['node', '-e', 'const assert=require("assert");let copied;const navigator={clipboard:{writeText:s=>copied=s}};const click=()=>{' + body + '};click();assert(copied.includes("HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask hyyzzz111/zenshi/zenshi-desktop"));'], check=True, timeout=10)
                info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
                self.assertEqual(info['ElectronAsarIntegrity']['Resources/app.asar']['hash'], m.header_hash(archive.read_bytes()))
                raw = archive.read_bytes()
                with self.assertRaises(ValueError):
                    m.patch_app(app)
                self.assertEqual(raw, archive.read_bytes())
                corrupt = bytearray(raw)
                corrupt[-1] ^= 1
                with self.assertRaises(ValueError):
                    m.read_archive(corrupt)


    def make_app(self, m, files, root):
        app = Path(root) / 'Zenshi.app'
        resources = app / 'Contents/Resources'
        resources.mkdir(parents=True)
        payload = b''.join(files.values())
        offset = 0
        entries = {}
        for name, data in files.items():
            entries[name] = {'size': len(data), 'offset': str(offset)}
            offset += len(data)
        tree = {'files': {}}
        for name, entry in entries.items():
            node = tree
            parts = name.split('/')
            for part in parts[:-1]:
                node = node['files'].setdefault(part, {'files': {}})
            node['files'][parts[-1]] = entry
        archive, digest = m.encode_archive(tree, payload)
        archive_path = resources / 'app.asar'
        archive_path.write_bytes(archive)
        (app / 'Contents/Info.plist').write_bytes(plistlib.dumps({
            'ElectronAsarIntegrity': {'Resources/app.asar': {'algorithm': 'SHA256', 'hash': digest}},
        }))
        return app, archive_path

    def app_bytes(self, app):
        return {path.relative_to(app): path.read_bytes() for path in app.rglob('*') if path.is_file()}

    def test_incompatible_layout_exits_42_and_preserves_archive(self):
        m = load()
        with tempfile.TemporaryDirectory() as tmp:
            app, archive = self.make_app(m, {'out/other.js': b'unchanged'}, tmp)
            before = self.app_bytes(app)
            result = subprocess.run(['/usr/bin/python3', str(SCRIPT), str(app)], capture_output=True)
            self.assertEqual(result.returncode, 42, result.stderr.decode())
            self.assertEqual(self.app_bytes(app), before)

    def test_incompatible_js_exits_42_and_preserves_archive(self):
        m = load()
        for source in (b'not an updater', b'async downloadUpdate(){}async downloadUpdate(){}'):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as tmp:
                app, archive = self.make_app(m, {'out/main/index.js': source}, tmp)
                before = self.app_bytes(app)
                result = subprocess.run(['/usr/bin/python3', str(SCRIPT), str(app)], capture_output=True)
                self.assertEqual(result.returncode, 42, result.stderr.decode())
                self.assertEqual(self.app_bytes(app), before)

    def test_corrupt_archive_exits_non_42(self):
        m = load()
        with tempfile.TemporaryDirectory() as tmp:
            app, archive = self.make_app(m, {'out/other.js': b'unchanged'}, tmp)
            raw = bytearray(archive.read_bytes())
            raw[16] ^= 1
            archive.write_bytes(raw)
            result = subprocess.run(['/usr/bin/python3', str(SCRIPT), str(app)], capture_output=True)
            self.assertNotEqual(result.returncode, 42)
            self.assertNotEqual(result.returncode, 0)

if __name__ == '__main__':
    unittest.main()
