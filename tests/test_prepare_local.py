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
        def run(command, **kwargs):
            if "--test-requirement" in command:
                return subprocess.CompletedProcess(command, 1)
            raise subprocess.CalledProcessError(1, command)

        with patch.object(module.subprocess, "run", side_effect=run) as mocked:
            with self.assertRaises(subprocess.CalledProcessError):
                module.prepare(self.app, "0.1.24")
            self.assertEqual(mocked.call_count, 2)
            self.assertEqual(mocked.call_args.args[0][0], "/usr/bin/python3")
            self.assertEqual(Path(mocked.call_args.args[0][1]).name, "patch-updater.py")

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
            if "--test-requirement" in command:
                return subprocess.CompletedProcess(command, 1)
            if "patch-updater.py" in command:
                return subprocess.CompletedProcess(command, 0)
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
            if "--test-requirement" in command:
                return subprocess.CompletedProcess(command, 1)
            (self.contents / "escape").symlink_to(self.app.parent)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(module.subprocess, "run", side_effect=run) as mocked:
            with self.assertRaises(ValueError):
                module.prepare(self.app, "0.1.24")
            self.assertEqual(mocked.call_count, 2)
    def test_valid_developer_id_app_is_preserved_and_marked_upstream(self):
        module = load_script()
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(module.subprocess, "run", side_effect=run):
            mode = module.prepare(self.app, "0.1.24")
        self.assertEqual(mode, "upstream")
        self.assertEqual((self.app.parent / ".zenshi-install-mode").read_text(), "upstream\n")
        self.assertTrue(any("--test-requirement" in arg for arg in calls[0]))
        self.assertFalse(any("patch-updater.py" in arg for command in calls for arg in command))
        self.assertFalse(any("--sign" in command for command in calls))

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS codesign")
    def test_real_requirement_syntax_distinguishes_developer_id_from_apple(self):
        module = load_script()
        commands = []

        def run(command, **kwargs):
            commands.append(command)
            return subprocess.CompletedProcess(command, 3 if "--test-requirement" in command else 42)

        with patch.object(module.subprocess, "run", side_effect=run):
            module.prepare(self.app, "0.1.24")
        command = commands[0]
        requirement = command[command.index("--test-requirement") + 1]
        self.assertTrue(requirement.startswith("="))
        self.assertIn("certificate leaf[field.1.2.840.113635.100.6.1.13] exists", requirement)
        self.assertIn("certificate 1[field.1.2.840.113635.100.6.2.6] exists", requirement)
        dev_id = subprocess.run(command[:-1] + ["/usr/bin/ditto"], check=False, capture_output=True)
        apple = subprocess.run(
            [module.CODESIGN, "--verify", "--deep", "--strict", "--test-requirement", "=anchor apple", "/usr/bin/ditto"],
            check=False, capture_output=True,
        )
        self.assertEqual(dev_id.returncode, 3, dev_id.stderr.decode("utf-8", "replace"))
        self.assertEqual(apple.returncode, 0, apple.stderr.decode("utf-8", "replace"))

    def test_codesign_command_error_is_not_treated_as_unsigned(self):
        module = load_script()
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 2)

        with patch.object(module.subprocess, "run", side_effect=run):
            with self.assertRaises(subprocess.CalledProcessError):
                module.prepare(self.app, "0.1.24")
        self.assertEqual(len(calls), 1)
        self.assertIn("--test-requirement", calls[0])

    def test_inner_codesign_command_error_stops_before_resigning(self):
        module = load_script()
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            if '--test-requirement' in command:
                return subprocess.CompletedProcess(command, 1)
            if '--verify' in command:
                return subprocess.CompletedProcess(command, 2)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(module.subprocess, 'run', side_effect=run):
            with self.assertRaises(subprocess.CalledProcessError):
                module.prepare(self.app, '0.1.24')
        self.assertFalse(any('--sign' in command for command in calls))
        self.assertFalse((self.app.parent / '.zenshi-install-mode').exists())

    def test_patch_42_marks_manual_without_signing_or_mutating_app(self):
        module = load_script()
        original = (self.contents / "MacOS" / "Zenshi").read_bytes()
        calls = []

        def run(command, **kwargs):
            if "--test-requirement" in command:
                return subprocess.CompletedProcess(command, 1)
            if any("patch-updater.py" in arg for arg in command):
                return subprocess.CompletedProcess(command, 42)
            return subprocess.CompletedProcess(command, 1)

        with patch.object(module.subprocess, "run", side_effect=run):
            mode = module.prepare(self.app, "0.1.24")
        self.assertEqual(mode, "manual")
        self.assertEqual((self.app.parent / ".zenshi-install-mode").read_text(), "manual\n")
        self.assertEqual((self.contents / "MacOS" / "Zenshi").read_bytes(), original)
        self.assertFalse(any("--sign" in command for command in calls))

    def test_patch_success_auto_signs_and_marks_patched(self):
        module = load_script()
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            if "patch-updater.py" in command:
                return subprocess.CompletedProcess(command, 0)
            if "--verify" in command and "--test-requirement" in command:
                return subprocess.CompletedProcess(command, 1)
            return subprocess.CompletedProcess(command, 0)

        with patch.object(module.subprocess, "run", side_effect=run):
            mode = module.prepare(self.app, "0.1.24")
        self.assertEqual(mode, "patched")
        self.assertEqual((self.app.parent / ".zenshi-install-mode").read_text(), "patched\n")
        self.assertTrue(any("--sign" in command for command in calls))
        self.assertEqual(calls[-1], [module.CODESIGN, "--verify", "--deep", "--strict", str(self.app)])

    def test_patch_error_and_marker_symlink_are_hard_failures(self):
        module = load_script()
        with patch.object(module.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            with self.assertRaises(subprocess.CalledProcessError):
                module.prepare(self.app, "0.1.24")
        marker = self.app.parent / ".zenshi-install-mode"
        marker.symlink_to(self.app)
        with patch.object(module.subprocess, "run", return_value=subprocess.CompletedProcess([], 42)):
            with self.assertRaises(ValueError):
                module.prepare(self.app, "0.1.24")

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
        self.assertFalse(any("--deep" in command and "--test-requirement" not in command for command in calls))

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
