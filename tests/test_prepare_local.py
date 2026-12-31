#!/usr/bin/env python3
import importlib.util
import plistlib
import shutil
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prepare-local.py"


def load_script():
    spec = importlib.util.spec_from_file_location("prepare_local", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PrepareLocalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Path(self.temp.name).resolve() / "Zenshi.app"
        self.contents = self.app / "Contents"
        (self.contents / "MacOS").mkdir(parents=True)
        (self.contents / "MacOS" / "Zenshi").write_bytes(b"\xcf\xfa\xed\xfe" + b"main")
        self.info = {"CFBundleIdentifier": "dev.zenshi.desktop", "CFBundleShortVersionString": "0.1.24", "CFBundleExecutable": "Zenshi"}
        self.write_info()

    def write_info(self):
        with (self.contents / "Info.plist").open("wb") as stream:
            plistlib.dump(self.info, stream)

    def test_rejects_wrong_identity_or_version_before_patch(self):
        module = load_script()
        for key, value in [("CFBundleIdentifier", "other.app"), ("CFBundleShortVersionString", "0.0.1")]:
            original = self.info[key]
            self.info[key] = value
            self.write_info()
            with patch.object(module.subprocess, "run") as run:
                with self.assertRaises(ValueError):
                    module.prepare(self.app, "0.1.24")
                run.assert_not_called()
            self.info[key] = original

    def test_rejects_escaping_and_dangling_symlinks_before_patch(self):
        module = load_script()
        link = self.contents / "escape"
        for target in [self.app.parent, self.app / "missing"]:
            link.symlink_to(target)
            with patch.object(module.subprocess, "run") as run:
                with self.assertRaises(ValueError):
                    module.prepare(self.app, "0.1.24")
                run.assert_not_called()
            link.unlink()

    def test_patch_failure_stops_before_signing(self):
        module = load_script()
        with patch.object(module.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "patch")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                module.prepare(self.app, "0.1.24")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0][0], "/usr/bin/python3")
            self.assertEqual(Path(run.call_args.args[0][1]).name, "patch-updater.py")

    def test_preserves_valid_inner_code_and_signs_invalid_inside_out(self):
        module = load_script()
        framework = self.contents / "Frameworks" / "Electron Framework.framework"
        framework.mkdir(parents=True)
        valid = framework / "Electron Framework"
        valid.write_bytes(b"\xcf\xfa\xed\xfe" + b"valid")
        unsigned = self.contents / "Resources" / "addon.node"
        unsigned.parent.mkdir()
        unsigned.write_bytes(b"\xcf\xfa\xed\xfe" + b"addon")
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            valid_targets = {str(valid), str(framework)}
            code = 0 if "--verify" not in command or "--deep" in command or command[-1] in valid_targets else 1
            return subprocess.CompletedProcess(command, code)

        with patch.object(module.subprocess, "run", side_effect=run):
            module.prepare(self.app, "0.1.24")
        signed = [command for command in calls if "--sign" in command]
        targets = [command[-1] for command in signed]
        self.assertNotIn(str(valid), targets)
        self.assertNotIn(str(framework), targets)
        self.assertIn(str(unsigned), targets)
        self.assertEqual(targets[-1], str(self.app))
        self.assertTrue(all("--deep" not in command for command in signed))
        self.assertTrue(all("--entitlements" not in command and command[command.index("--sign") + 1] == "-" for command in signed))
        self.assertEqual(calls[-1], ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(self.app)])

    def test_patch_cannot_introduce_escape_before_signing(self):
        module = load_script()

        def run(command, **kwargs):
            (self.contents / "escape").symlink_to(self.app.parent)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(module.subprocess, "run", side_effect=run) as mocked:
            with self.assertRaises(ValueError):
                module.prepare(self.app, "0.1.24")
            self.assertEqual(mocked.call_count, 1)

    def test_sign_failure_stops_before_final_verification(self):
        module = load_script()
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            if "--sign" in command:
                raise subprocess.CalledProcessError(1, command)
            return subprocess.CompletedProcess(command, 1 if "--verify" in command else 0)

        with patch.object(module.subprocess, "run", side_effect=run):
            with self.assertRaises(subprocess.CalledProcessError):
                module.prepare(self.app, "0.1.24")
        self.assertFalse(any("--deep" in command for command in calls))

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS codesign")
    def test_real_codesign_with_stub_patch_preserves_signed_inner_binary(self):
        scripts = self.app.parent / "scripts"
        scripts.mkdir()
        shutil.copyfile(SCRIPT, scripts / SCRIPT.name)
        (scripts / "patch-updater.py").write_text("# updater patch stub\n")
        shutil.copyfile("/usr/bin/true", self.contents / "MacOS" / "Zenshi")
        (self.contents / "MacOS" / "Zenshi").chmod(0o755)
        resources = self.contents / "Resources"
        resources.mkdir()
        inner = resources / "vendor.node"
        shutil.copyfile("/usr/bin/true", inner)
        before = inner.read_bytes()
        subprocess.run(["/usr/bin/python3", str(scripts / SCRIPT.name), str(self.app), "0.1.24"], check=True, capture_output=True)
        self.assertEqual(inner.read_bytes(), before)
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(self.app)], check=True, capture_output=True)


if __name__ == "__main__":
    unittest.main()
