#!/usr/bin/env python3
"""Validate a stable Zenshi release and update the CLI Formula or desktop Cask."""
import argparse
import difflib
import fcntl
import hashlib
import plistlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile

REPO = 'Zenshi-dev/zenshi'
RELEASES = f'repos/{REPO}/releases/'
API = 'https://api.github.com/' + RELEASES
DOWNLOAD = f'https://github.com/{REPO}/releases/download/'
VERSION = r'(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fetch(url, timeout=None):
    curl_timeout = timeout if timeout is not None else 120
    process_timeout = curl_timeout + 10 if timeout is not None else 130
    try:
        return subprocess.run(['curl', '-q', '-fsSL', '--connect-timeout', '10', '--max-time', str(curl_timeout),
                               '--proto', '=https', '--proto-redir', '=https', url],
                              check=True, stdout=subprocess.PIPE, timeout=process_timeout).stdout
    except subprocess.CalledProcessError as error:
        if error.returncode == 22 and url.startswith(API):
            print('GitHub API HTTP request failed: check the release tag and API rate limits; '
                  'if rate-limited, wait for the quota to reset before retrying. To use GitHub CLI, pass --gh.', file=sys.stderr)
        raise


def render(template, version, digest):
    return template.replace('@VERSION@', version).replace('@SHA256@', digest)


def old_release(template, old):
    pattern = re.escape(template)
    for placeholder, name, value in [('@VERSION@', 'version', VERSION), ('@SHA256@', 'sha', '[0-9a-f]{64}')]:
        token = re.escape(placeholder)
        pattern = pattern.replace(token, f'(?P<{name}>{value})', 1).replace(token, f'(?P={name})')
    match = re.fullmatch(pattern, old)
    require(match is not None, 'Formula differs from the managed template; refusing to overwrite')
    return match['version'], match['sha']


def validate_cli(raw, directory, verify_only_static=False):
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        members = archive.getmembers()
        seen = set()
        total = 0
        for member in members:
            name = member.name
            while name.startswith('./'):
                name = name[2:]
            if name in ('', '.') and member.isdir():
                continue
            path = PurePosixPath(name)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in name,
                    'Unsafe archive path')
            require(path.parts and path.parts[0] == 'cli' and (member.isdir() or member.isfile()),
                    'Archive must contain only regular CLI files and directories')
            require(name not in seen, 'Duplicate archive path')
            seen.add(name)
            total += member.size
            require(total <= 256 * 1024 * 1024, 'Archive exceeds extraction limit')
            target = directory.joinpath(*path.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.extractfile(member).read())
                target.chmod(member.mode & 0o777)
    package = json.loads((directory / 'cli/package.json').read_text())
    require(isinstance(package, dict) and not package.get('dependencies'), 'CLI must not require npm dependencies')
    entry = directory / 'cli/dist/bin.js'
    require(entry.is_file() and os.access(entry, os.X_OK), 'CLI entry point must be executable')
    with entry.open('rb') as handle:
        require(re.fullmatch(rb'#!(?:/usr/bin/env node|/\S*/node)\r?\n?', handle.readline()) is not None,
                'CLI entry point must have a node shebang')
    if not verify_only_static:
        home = directory / 'home'
        home.mkdir()
        tmp = home / 'tmp'
        tmp.mkdir()
        env = dict(PATH=os.environ.get('PATH', os.defpath), HOME=str(home),
                   XDG_CONFIG_HOME=str(home / '.config'), XDG_CACHE_HOME=str(home / '.cache'),
                   XDG_DATA_HOME=str(home / '.local/share'), CI='1', NO_COLOR='1',
                   TMPDIR=str(tmp), TMP=str(tmp), TEMP=str(tmp))
        node_version = subprocess.run(['node', '--version'], env=env, cwd=home, check=True,
                                      capture_output=True, text=True, timeout=10).stdout
        require(re.fullmatch(r'v([0-9]+)\.[0-9]+\.[0-9]+\s*', node_version) is not None
                and int(node_version.split('.')[0][1:]) >= 22, 'Node.js >=22 is required')
        result = subprocess.run([str(entry), 'plugin', 'list'], cwd=home, env=env,
                                check=True, capture_output=True, text=True, timeout=30)
        require(result.stdout == 'No CLI-installed plugins yet. Try: zenshi plugin discover\n',
                'Unexpected plugin list output')


def validate_desktop(raw, directory, version):
    image = directory / 'Zenshi.dmg'
    image.write_bytes(raw)
    mount = directory / 'volume'
    mount.mkdir()
    subprocess.run(['hdiutil', 'attach', '-readonly', '-nobrowse', '-noautoopen', '-mountpoint', mount, image],
                   check=True, timeout=90)
    try:
        app = mount / 'Zenshi.app'
        require(app.is_dir() and not app.is_symlink(), 'Expected Zenshi.app in the DMG root')
        subprocess.run(['codesign', '--verify', '--deep', '--strict', '--verbose=4', app], check=True, timeout=90)
        requirement = ('=anchor apple generic and certificate leaf[field.1.2.840.113635.100.6.1.13] exists '
                       'and identifier "dev.zenshi.desktop"')
        subprocess.run(['codesign', '--verify', '-R', requirement, app], check=True, timeout=30)
        subprocess.run(['codesign', '--display', '--verbose=4', app], check=True, timeout=30)
        actual = subprocess.check_output(['plutil', '-extract', 'CFBundleShortVersionString', 'raw',
                                          app / 'Contents/Info.plist'], text=True, timeout=10).strip()
        require(actual == version, 'Desktop app version does not match the release')
        subprocess.run(['lipo', app / 'Contents/MacOS/Zenshi', '-verify_arch', 'arm64'], check=True, timeout=10)
        subprocess.run(['spctl', '--assess', '--type', 'execute', '--verbose=4', app], check=True, timeout=120)
    finally:
        subprocess.run(['hdiutil', 'detach', mount], check=True, timeout=60)


def validate_local_desktop(raw, version):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)), 'Duplicate ZIP archive path')
        for name in names:
            path = PurePosixPath(name)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in name,
                    'Unsafe archive path')
            require(path.parts and path.parts[0] == 'Zenshi.app', 'Expected only Zenshi.app in ZIP root')
        require(archive.testzip() is None, 'Corrupt ZIP archive')
        info = plistlib.loads(archive.read('Zenshi.app/Contents/Info.plist'))
        require(info.get('CFBundleShortVersionString') == version, 'App version does not match the release')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', help='stable release version, with optional v prefix')
    parser.add_argument('--gh', action='store_true', help='read release metadata using GitHub CLI')
    parser.add_argument('--dry-run', action='store_true', help='validate and print a diff without writing')
    parser.add_argument('--verify-only-static', action='store_true',
                        help='validate archive contents without executing the CLI entry point')
    parser.add_argument('--desktop', action='store_true', help='update the Apple Silicon desktop Cask only')
    parser.add_argument('--desktop-local', action='store_true',
                        help='update the opt-in personal local-signing desktop Cask only')
    parser.add_argument('--check-new', action='store_true', help='print a new desktop version without downloading or writing')
    args = parser.parse_args()
    require(not args.check_new or args.desktop or args.desktop_local, '--check-new requires a desktop mode')
    require(not (args.desktop and args.desktop_local), '--desktop and --desktop-local are mutually exclusive')
    version = args.version
    if version is not None:
        version = version.removeprefix('v')
        require(re.fullmatch(VERSION, version) is not None, 'Expected a stable X.Y.Z version')
    root = Path(__file__).resolve().parents[1]
    path = 'Casks/zenshi-desktop-local.rb' if args.desktop_local else ('Casks/zenshi-desktop.rb' if args.desktop else 'Formula/zenshi.rb')
    formula = root / path
    lock = (root / 'scripts' / (formula.name + '.in')).open()
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        template = lock.read()
        require('@VERSION@' in template and '@SHA256@' in template, 'Invalid formula template')
        require(not formula.is_symlink(), 'Formula must not be a symlink')
        old = formula.read_text() if formula.exists() else None
        old_stat = formula.stat() if formula.exists() else None
        previous = old_release(template, old) if old is not None else None
        endpoint = 'tags/v' + version if version else 'latest'
        if args.gh:
            metadata = subprocess.run(['gh', 'api', '--hostname', 'github.com',
                                       RELEASES + endpoint],
                                      check=True, stdout=subprocess.PIPE, timeout=130).stdout
        else:
            metadata = fetch(API + endpoint)
        release = json.loads(metadata)
        require(isinstance(release, dict) and release.get('draft') is False and release.get('prerelease') is False,
                'API did not return a stable release (check rate limits and tag)')
        tag = release.get('tag_name', '')
        require(isinstance(tag, str) and re.fullmatch('v' + VERSION, tag) is not None, 'Invalid release tag')
        require(version is None or tag == 'v' + version, 'API returned a different release')
        version = tag[1:]
        if previous:
            require(tuple(map(int, version.split('.'))) >= tuple(map(int, previous[0].split('.'))),
                    'Refusing a release downgrade')
        if args.desktop_local:
            name = f'Zenshi-{version}-arm64-mac.zip'
        elif args.desktop:
            name = f'Zenshi-{version}-arm64.dmg'
        else:
            name = f'zenshi-sidecar-{version}.tar.gz'
        assets = release.get('assets')
        require(isinstance(assets, list), 'Missing assets')
        downloaded = []
        metadata_only = (args.desktop or args.desktop_local) and previous is not None and version == previous[0]
        for asset_name in ((name,) if (args.desktop or args.desktop_local) else (name, name + '.sha256')):
            matches = [asset for asset in assets if isinstance(asset, dict) and asset.get('name') == asset_name]
            if args.check_new and not matches:
                print('No matching desktop ZIP in this release; skipping desktop update' if args.desktop_local else
                      'No desktop DMG in this release; skipping desktop update', file=sys.stderr)
                return
            require(len(matches) == 1, 'Expected exactly one asset: ' + asset_name)
            asset = matches[0]
            expected_url = DOWNLOAD + tag + '/' + asset_name
            require(asset.get('browser_download_url') == expected_url, 'Unexpected asset URL')
            api_digest = asset.get('digest')
            require(isinstance(api_digest, str) and re.fullmatch(r'sha256:[0-9a-f]{64}', api_digest) is not None,
                    'Missing or invalid API SHA256 digest')
            if asset_name == name:
                digest = api_digest[7:]
            if metadata_only or args.check_new:
                break
            raw = fetch(expected_url, timeout=900 if args.desktop_local else None)
            require('sha256:' + hashlib.sha256(raw).hexdigest() == api_digest, 'API digest mismatch')
            downloaded.append(raw)
        if previous and version == previous[0]:
            require(digest == previous[1], 'Same-version asset drift; refusing to overwrite')
        if args.check_new:
            if not metadata_only:
                print(version)
            return
        if args.desktop or args.desktop_local:
            proof = ' (metadata only)' if metadata_only else (' and downloaded local ZIP' if args.desktop_local else ' and downloaded DMG')
        else:
            raw, checksum = downloaded
            require(re.fullmatch(re.escape(digest) + r' [ *]' + re.escape(name) + r'\n?', checksum.decode('ascii')) is not None,
                    'Checksum file must exactly match the archive name and SHA256')
            proof = ' and checksum file'
        new = render(template, version, digest)
        with tempfile.TemporaryDirectory(prefix='zenshi-update-') as tmp:
            directory = Path(tmp)
            if not args.desktop and not args.desktop_local:
                validate_cli(raw, directory, args.verify_only_static)
            elif not metadata_only:
                if args.desktop_local:
                    validate_local_desktop(raw, version)
                else:
                    validate_desktop(raw, directory, version)
            candidate = directory / formula.name
            candidate.write_text(new)
            subprocess.run(['ruby', '-c', str(candidate)], check=True, capture_output=True, timeout=10)
        print('Version: ' + (previous[0] if previous else '(none)') + ' -> ' + version)
        print('SHA256: ' + (previous[1] if previous else '(none)') + ' -> ' + digest)
        print('SHA256 verified against API digest' + proof)
        if args.dry_run:
            sys.stdout.writelines(difflib.unified_diff((old or '').splitlines(True), new.splitlines(True),
                                                     fromfile=path, tofile=path))
            print(f'Dry run: {path} is already up to date' if old == new
                  else f'Dry run: would update {path} to {version}')
            return
        if old == new:
            print(f'{path} is already up to date')
            return
        require(not formula.is_symlink() and (formula.stat() if formula.exists() else None) == old_stat
                and (formula.read_text() if formula.exists() else None) == old,
                'Formula changed concurrently; refusing to overwrite')
        temp_name = None
        try:
            formula.parent.mkdir(exist_ok=True)
            with tempfile.NamedTemporaryFile(mode='w', dir=formula.parent, prefix='.zenshi-', delete=False) as handle:
                temp_name = handle.name
                handle.write(new)
                handle.flush()
                os.fsync(handle.fileno())
                os.fchmod(handle.fileno(), 0o644)
            os.replace(temp_name, formula)
        finally:
            if temp_name and os.path.exists(temp_name):
                os.unlink(temp_name)
        print(f'Updated {path} to {version}')
    finally:
        lock.close()


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, zipfile.BadZipFile, plistlib.InvalidFileException, subprocess.SubprocessError) as error:
        print('update: ' + str(error), file=sys.stderr)
        sys.exit(1)
