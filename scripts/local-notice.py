#!/usr/bin/env python3
"""Print the install-mode notice from the marker left in Homebrew's staged path."""

import shlex
import sys
from pathlib import Path


def main(argv):
    if len(argv) != 3:
        raise SystemExit('usage: local-notice.py MARKER APP')
    marker, app = map(Path, argv[1:])
    mode = marker.read_text().strip()
    if mode == 'upstream':
        print('保留了有效的 Apple Developer ID Application 签名；未修改签名。')
    elif mode == 'patched':
        print('补丁已应用，应用已自动临时签名；后续请刷新公开 Cask，并使用 Homebrew 更新。')
    elif mode == 'manual':
        print('补丁未生效；应用未自动临时签名，是否签名由你决定。')
        print('如决定签名，请先退出应用，再执行：')
        quoted_app = shlex.quote(str(app))
        print('/usr/bin/codesign --force --deep --sign - --preserve-metadata=entitlements ' + quoted_app)
        print('/usr/bin/codesign --verify --deep --strict ' + quoted_app)
        print('每次升级（包括应用内升级）后，如仍需临时签名，请重新执行上述签名和验证命令。')
    else:
        raise ValueError('invalid install mode marker')


if __name__ == '__main__':
    try:
        main(sys.argv)
    except (OSError, ValueError) as error:
        print('local install notice failed: {}'.format(error), file=sys.stderr)
        raise SystemExit(1)
