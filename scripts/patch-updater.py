#!/usr/bin/python3
"""Patch an expected desktop bundle only inside a Homebrew staging directory."""
import hashlib
import json
import os
import re
from pathlib import Path
import plistlib
import struct
import sys

TAP_OWNER = 'hyyzzz111'
TAP_REPOSITORY = 'homebrew-zenshi'
DEFAULT_TAP = TAP_OWNER + '/' + TAP_REPOSITORY.removeprefix('homebrew-')
TAP = os.environ.get('ZENSHI_HOMEBREW_TAP', DEFAULT_TAP)
if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*/[A-Za-z0-9][A-Za-z0-9_-]*', TAP):
    raise ValueError('Invalid Homebrew tap name')
COMMAND = '/usr/bin/python3 "$(brew --repository ' + TAP + ')/scripts/update.sh" --desktop && HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask ' + TAP + '/zenshi-desktop'
MESSAGE = '请先刷新公开 Cask，再通过 Homebrew 更新：' + COMMAND
ID = r'[A-Za-z_$][A-Za-z0-9_$]*'

class UpdaterIncompatible(ValueError):
    """The verified updater bundle is a known, unsupported layout."""


def substitute(source, pattern, replacement):
    matches = list(re.finditer(pattern, source))
    if len(matches) != 1:
        raise UpdaterIncompatible('Unexpected updater structure or match count: ' + pattern[:70])
    match = matches[0]
    return source[:match.start()] + replacement(match) + source[match.end():]


def patch_settings(source):
    pattern = r'(?P<lang>' + ID + r')\?`发现新版本 v\$\{(?P<state>' + ID + r')\.availableRelease\.version\}`:`v\$\{(?P=state)\.availableRelease\.version\} available`'
    def notice(m):
        version = m['state'] + '.availableRelease.version'
        return '(' + m['lang'] + '?' + json.dumps('发现新版本 v', ensure_ascii=False) + '+' + version + '+' + json.dumps('，' + MESSAGE, ensure_ascii=False) + ':' + json.dumps('New version v') + '+' + version + '+' + json.dumps('. Refresh the public Cask, then update via Homebrew: ' + COMMAND) + ')'
    source = substitute(source, pattern, notice)
    downloaded = r'(?P<lang>' + ID + r')\?`v\$\{(?P<state>' + ID + r')\.availableRelease\.version\} 已下载完成，可立即重启安装`:`v\$\{(?P=state)\.availableRelease\.version\} downloaded and ready to install`'
    if 'downloaded and ready to install' in source:
        source = substitute(source, downloaded, notice)
    return source


def patch_notification(source):
    pattern = (r'const (?P<down>' + ID + r')=(?P<state>' + ID + r')\.status==="downloading",(?P<ready>' + ID + r')=(?P=state)\.status==="downloaded",(?P<ver>' + ID + r')=(?P=state)\.availableRelease\?\.version,(?P<label>' + ID + r')=(?P=down)\?(?P<lang>' + ID + r')\?"更新中…":"Updating…":(?P=lang)\?"发现更新":"Update Available"')
    variables = {}
    def label(m):
        variables.update(m.groupdict())
        return ('const ' + m['down'] + '=false,' + m['ready'] + '=false,' + m['ver'] + '=' + m['state'] + '.availableRelease?.version,' + m['label'] + '=' + m['lang'] + '?' + json.dumps('通过 Homebrew 更新 · 复制命令', ensure_ascii=False) + ':' + json.dumps('Update via Homebrew · Copy command'))
    source = substitute(source, pattern, label)
    helper_pattern = r'async function (?P<copy>' + ID + r')\((?P<arg>' + ID + r')\)\{if\(typeof window<"u"\)\{const (?P<bridge>' + ID + r')=window\.zenshiBridge;if\((?P=bridge)&&typeof (?P=bridge)\.invoke=="function"\)try\{return await (?P=bridge)\.invoke\("clipboard\.writeText"'
    helpers = list(re.finditer(helper_pattern, source))
    if len(helpers) != 1:
        raise UpdaterIncompatible('Expected one existing clipboard helper')
    click = r'(?P<click>' + ID + r')=\(\)=>\{if\(!' + re.escape(variables['down']) + r'\)\{if\(' + re.escape(variables['ready']) + r'\)\{if\(' + ID + r'\.length>0\)\{' + ID + r'\(!0\);return\}' + ID + r'\?\.\(\);return\}' + ID + r'\?\.\(\)\}\}'
    source = substitute(source, click, lambda m: m['click'] + '=()=>{void ' + helpers[0]['copy'] + '(' + json.dumps(COMMAND) + ')}')
    tooltip = re.escape(variables['ready']) + r'\?' + re.escape(variables['lang']) + r'\?"已就绪，点击重启更新":"Ready — click to restart & update":' + re.escape(variables['label'])
    source = substitute(source, tooltip, lambda m: variables['label'])
    source = substitute(source, '"data-testid":"manual-update-button"', lambda m: '"data-testid":"manual-update-button",title:' + json.dumps(MESSAGE, ensure_ascii=False))
    return source

def patch_settings_buttons(source):
    command = json.dumps(COMMAND)
    replacement = 'onClick:()=>{void navigator.clipboard?.writeText(' + command + ')}'
    action_count = 0
    for invoke in ('"updater.download"', '"updater.install"'):
        positions = [m.start() for m in re.finditer(re.escape(invoke), source)]
        if len(positions) not in (1, 2):
            raise UpdaterIncompatible('Unexpected SettingsView update action count: ' + invoke)
        action_count += len(positions)
        replacements = []
        for position in positions:
            start = source.rfind('onClick:', 0, position)
            previous = source.rfind(',className:', 0, position)
            end = source.find(',className:', position)
            next_button = source.find('onClick:', position + 1)
            next_children = source.find('children:', position)
            if (start < 0 or start < previous or end < 0
                    or 0 <= next_button < end or 0 <= next_children < end):
                raise UpdaterIncompatible('Missing settings update click handler')
            if replacements and start < replacements[-1][1]:
                raise UpdaterIncompatible('Overlapping settings update click handlers')
            replacements.append((start, end))
        for start, end in reversed(replacements):
            source = source[:start] + replacement + source[end:]
    if source.count(replacement) != action_count:
        raise UpdaterIncompatible('Settings update copy action count mismatch')
    lang = re.search(r'children:(?P<lang>' + ID + r')\?`下载 v', source)
    if lang:
        source = re.sub(r'children:\{?' + re.escape(lang['lang']) + r'\?`下载 v\$\{' + ID + r'\}`:`Download v\$\{' + ID + r'\}`', 'children:' + lang['lang'] + '?"复制升级命令":"Copy upgrade command"', source)
        source = re.sub(r'children:\{?' + re.escape(lang['lang']) + r'\?`重启安装\$\{' + ID + r'\?` v\$\{' + ID + r'\}`:""\}`:`Restart to install\$\{' + ID + r'\?` v\$\{' + ID + r'\}`:""\}`', 'children:' + lang['lang'] + '?"复制升级命令":"Copy upgrade command"', source)
        source = source.replace('children:s("settings.download")', 'children:s("settings.checkUpdates").includes("检查")?"复制升级命令":"Copy upgrade command"')
        source = source.replace('children:s("settings.installAndRestart")', 'children:s("settings.checkUpdates").includes("检查")?"复制升级命令":"Copy upgrade command"')
    if 'updater.download' in source or 'updater.install' in source:
        raise UpdaterIncompatible('SettingsView still exposes an updater download/install action')
    if 'settings.download' in source or 'settings.installAndRestart' in source:
        raise UpdaterIncompatible('SettingsView still advertises download or install')
    if source.count('复制升级命令') != action_count:
        raise UpdaterIncompatible('Settings update copy label count mismatch')
    return source

def patch_app_update_callbacks(source):
    command = json.dumps(COMMAND)
    pattern = r'onDownloadUpdate:\(\)=>\{.*?\},onInstallUpdate:\(\)=>\{.*?\}\}\),e\.jsxs'
    source = substitute(source, pattern, lambda m: 'onDownloadUpdate:()=>{void navigator.clipboard?.writeText(' + command + ')},onInstallUpdate:()=>{void navigator.clipboard?.writeText(' + command + ')}}),e.jsxs')
    if 'updater.download' in source or 'updater.install' in source:
        raise UpdaterIncompatible('Main renderer still exposes updater download/install')
    return source


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def integrity(data, block_size=4194304):
    return {'algorithm': 'SHA256', 'hash': sha256(data), 'blockSize': block_size,
            'blocks': [sha256(data[i:i + block_size]) for i in range(0, len(data), block_size)]}


def patch_main(source):
    for anchor in ('async downloadUpdate(){', 'async applyUpdateAndRestart(){', '}rollbackRuntime('):
        if source.count(anchor) != 1:
            raise UpdaterIncompatible('Unexpected updater method count: ' + anchor)
    start = source.index('async downloadUpdate(){')
    end = source.index('}rollbackRuntime(', start) + 1
    if not start < source.index('async applyUpdateAndRestart(){') < end:
        raise UpdaterIncompatible('Unexpected updater method order')
    message = json.dumps(MESSAGE, ensure_ascii=False)
    replacement = ('async downloadUpdate(){return this.setState({status:this.state.availableRelease?"available":"idle",'
                   'downloadedPath:void 0,downloadProgressPct:0,lastError:void 0})}'
                   'async applyUpdateAndRestart(){return {ok:false,restarting:false,message:' + message + '}}')
    return source[:start] + replacement + source[end:]


def header_hash(raw):
    size = struct.unpack_from('<I', raw, 12)[0]
    return sha256(raw[16:16 + size])


def read_archive(raw):
    if len(raw) < 16:
        raise ValueError('Invalid ASAR header')
    four, header_size, payload_size, text_size = struct.unpack_from('<4I', raw)
    if (four != 4 or header_size != payload_size + 4 or text_size > payload_size - 4
            or 8 + header_size > len(raw) or header_size % 4):
        raise ValueError('Unexpected ASAR header framing')
    header = json.loads(raw[16:16 + text_size])
    base = 8 + header_size
    files = {}

    def walk(tree, prefix=''):
        for name, entry in tree['files'].items():
            path = prefix + name
            if 'files' in entry:
                walk(entry, path + '/')
            elif 'offset' in entry and not entry.get('unpacked'):
                offset, size = int(entry['offset']), entry['size']
                if offset < 0 or size < 0 or base + offset + size > len(raw):
                    raise ValueError('Invalid ASAR file range: ' + path)
                data = raw[base + offset:base + offset + size]
                expected = entry.get('integrity')
                if expected and (expected.get('algorithm') != 'SHA256' or integrity(data, expected['blockSize']) != expected):
                    raise ValueError('ASAR entry integrity mismatch: ' + path)
                files[path] = data

    walk(header)
    return header, files


def encode_archive(header, payload):
    text = json.dumps(header, ensure_ascii=False, separators=(',', ':')).encode()
    padding = b'\0' * (-len(text) % 4)
    header_pickle = struct.pack('<II', 4 + len(text) + len(padding), len(text)) + text + padding
    return struct.pack('<II', 4, len(header_pickle)) + header_pickle + payload, sha256(text)


def patch_app(app):
    info_path = app / 'Contents/Info.plist'
    info = plistlib.loads(info_path.read_bytes())
    archive = app / 'Contents/Resources/app.asar'
    raw = archive.read_bytes()
    record = info.get('ElectronAsarIntegrity', {}).get('Resources/app.asar')
    if not record or record.get('algorithm') != 'SHA256' or record.get('hash') != header_hash(raw):
        raise ValueError('Electron ASAR header integrity mismatch')
    header, files = read_archive(raw)
    main = 'out/main/index.js'
    if main not in files:
        raise UpdaterIncompatible('Missing bundled updater')
    changed = {main}
    files[main] = patch_main(files[main].decode()).encode()
    for pattern, patcher in ((r'out/renderer/assets/SettingsView-[A-Za-z0-9_-]+\.js', lambda text: patch_settings_buttons(patch_settings(text))), (r'out/renderer/assets/chat-canvas-[A-Za-z0-9_-]+\.js', patch_notification), (r'out/renderer/assets/index-[A-Za-z0-9_-]+\.js', patch_app_update_callbacks)):
        names = [name for name in files if re.fullmatch(pattern, name)]
        if len(names) != 1:
            raise UpdaterIncompatible('Expected one renderer chunk: ' + pattern)
        name = names[0]
        files[name] = patcher(files[name].decode()).encode()
        changed.add(name)
    payload = bytearray()

    def rebuild(tree, prefix=''):
        for name, entry in tree['files'].items():
            path = prefix + name
            if 'files' in entry:
                rebuild(entry, path + '/')
            elif path in files:
                data = files[path]
                entry['offset'], entry['size'] = str(len(payload)), len(data)
                if path in changed:
                    entry['integrity'] = integrity(data, entry.get('integrity', {}).get('blockSize', 4194304))
                payload.extend(data)

    rebuild(header)
    updated, digest = encode_archive(header, payload)
    read_archive(updated)
    record['hash'] = digest
    # Signing is performed by prepare-local.py only after this entire patch succeeds.
    temporary = archive.with_suffix('.asar.local-tmp')
    try:
        temporary.write_bytes(updated)
        temporary.replace(archive)
        info_path.write_bytes(plistlib.dumps(info))
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('Usage: patch-updater.py <Zenshi.app>')
        patch_app(Path(sys.argv[1]))
    except UpdaterIncompatible:
        sys.exit(42)
    except Exception as error:
        sys.exit('Local updater patch failed: ' + str(error))
