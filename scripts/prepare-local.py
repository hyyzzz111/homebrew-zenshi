#!/usr/bin/env python3
"""Prepare the staged Homebrew app without changing valid Developer ID builds."""

import os
import plistlib
import subprocess
import sys
from pathlib import Path


CODESIGN = "/usr/bin/codesign"
MACHO_MAGICS = {b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca", b"\xca\xfe\xba\xbf", b"\xbf\xba\xfe\xca"}


def validate(app, version):
    if app.is_symlink() or app.name != "Zenshi.app" or not app.is_dir():
        raise ValueError("Expected a staged, non-symlink Zenshi.app directory")
    root = app.resolve(strict=True)
    for installed in (Path("/Applications"), Path.home() / "Applications", Path("/System"), Path("/Library")):
        if root == installed or installed in root.parents:
            raise ValueError("Refusing to modify an installed application")
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            item = Path(directory) / name
            if item.is_symlink():
                try:
                    item.resolve(strict=True).relative_to(root)
                except (OSError, RuntimeError, ValueError) as error:
                    raise ValueError("Unsafe app symlink: " + str(item)) from error
    with (root / "Contents" / "Info.plist").open("rb") as stream:
        info = plistlib.load(stream)
    if info.get("CFBundleIdentifier") != "dev.zenshi.desktop":
        raise ValueError("Unexpected app bundle identifier")
    if info.get("CFBundleShortVersionString") != version:
        raise ValueError("Unexpected app version")
    if info.get("CFBundleExecutable") != "Zenshi" or not (root / "Contents" / "MacOS" / "Zenshi").is_file():
        raise ValueError("Unexpected app executable")
    return root


def write_mode(app, mode):
    marker = app.parent / ".zenshi-install-mode"
    with marker.open("x", encoding="utf-8") as stream:
        stream.write(mode + "\n")


def prepare(app, version):
    app = validate(Path(app), version)
    marker = app.parent / ".zenshi-install-mode"
    if marker.is_symlink() or (marker.exists() and not marker.is_file()):
        raise ValueError("Unsafe install-mode marker")
    if marker.exists():
        marker.unlink()

    requirement = "=anchor apple generic and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
    signature = subprocess.run(
        [CODESIGN, "--verify", "--deep", "--strict", "--test-requirement", requirement, str(app)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    ).returncode
    if signature not in (0, 1, 3):
        command = [CODESIGN, "--verify", "--deep", "--strict", "--test-requirement", requirement, str(app)]
        raise subprocess.CalledProcessError(signature, command)
    upstream = signature == 0
    if upstream:
        write_mode(app, "upstream")
        return "upstream"

    patcher = Path(__file__).resolve().with_name("patch-updater.py")
    result = subprocess.run(["/usr/bin/python3", str(patcher), str(app)], check=False)
    if result.returncode == 42:
        write_mode(app, "manual")
        return "manual"
    if result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, result.args)
    validate(app, version)

    targets = set()
    for directory, dirs, files in os.walk(app, followlinks=False):
        parent = Path(directory)
        for name in dirs:
            item = parent / name
            if not item.is_symlink() and item.suffix in {".app", ".framework", ".xpc", ".bundle"}:
                targets.add(item)
        for name in files:
            item = parent / name
            if item.is_symlink():
                continue
            with item.open("rb") as stream:
                if stream.read(4) in MACHO_MAGICS:
                    targets.add(item)

    # Sign inside-out, without --deep: valid vendor signatures stay untouched.
    for target in sorted(targets, key=lambda path: (-len(path.parts), str(path))) + [app]:
        if target != app:
            result = subprocess.run([CODESIGN, "--verify", "--strict", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            if result.returncode == 0:
                continue
            if result.returncode not in (1, 3):
                raise subprocess.CalledProcessError(result.returncode, result.args)
        subprocess.run([CODESIGN, "--force", "--sign", "-", "--preserve-metadata=entitlements", str(target)], check=True)
    subprocess.run([CODESIGN, "--verify", "--deep", "--strict", str(app)], check=True)
    write_mode(app, "patched")
    return "patched"


def main():
    if len(sys.argv) != 3:
        raise SystemExit("Usage: prepare-local.py APP VERSION")
    try:
        prepare(sys.argv[1], sys.argv[2])
    except (OSError, ValueError, subprocess.CalledProcessError, plistlib.InvalidFileException) as error:
        raise SystemExit("Local app preparation failed: " + str(error)) from error


if __name__ == "__main__":
    main()
