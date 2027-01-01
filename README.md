# homebrew-zenshi

通过 Homebrew 安装 [Zenshi 官方发布](https://github.com/Zenshi-dev/zenshi/releases)的 CLI 或 Apple Silicon 桌面版。此 Tap 不从源码构建。

## 从公共 Tap 安装

```sh
TAP_OWNER='hyyzzz111'
TAP_REPOSITORY="homebrew-zenshi"
TAP="${TAP_OWNER}/${TAP_REPOSITORY#homebrew-}"
brew tap "$TAP"
brew install --formula "$TAP/zenshi"
```

如果 Homebrew 要求授信，先检查 [Formula](Formula/zenshi.rb) 或 [Cask](Casks/zenshi-desktop.rb)，再按提示仅信任所选包。

公开 Cask 下载上游 arm64 ZIP，安装时检查签名：有效 Apple Developer ID 签名原样保留；否则补丁适配则自动打补丁并本地临签；补丁明确失效时原样安装并提示手动签名命令。Apple Silicon 用户可用 `brew install --cask "$TAP/zenshi-desktop"` 安装。

更新时先运行 `brew update`，再按需运行 `brew upgrade --formula "$TAP/zenshi"` 或 `brew upgrade --cask "$TAP/zenshi-desktop"`。GitHub Actions 只更新 Tap，不会自动升级本机应用。以下 `local/zenshi` 示例用于本地开发，已添加公共 Tap 的用户无需再添加本地副本。

公式下载官方 `zenshi-sidecar-X.Y.Z.tar.gz`，安装其中的 `cli/package.json` 和 `cli/dist/`，使用 Homebrew 的 Node.js 运行。上游要求 Node.js >= 22，无需 `npm install`。

## 从本地 Git Tap 安装

需要 Homebrew、Git，以及包含已提交公式的本仓库。维护脚本还需要 Python >= 3.9、curl、Ruby 和 Node.js >= 22。本文不代表任何平台已通过验证。

1. 进入本仓库的真实路径，确认公式已提交。`file://` 克隆只包含 Git 提交，不包含未提交修改。

   ```sh
   cd /absolute/path/to/homebrew-zenshi
   git status --short
   git log -1 --oneline
   TAP_SOURCE="$(pwd -P)"
   brew tap local/zenshi "file://$TAP_SOURCE"
   ```

2. 阅读 `Formula/zenshi.rb`。如果 Homebrew 要求授信，只授信这个公式，再安装。

   ```sh
   brew trust --formula local/zenshi/zenshi
   brew install --formula local/zenshi/zenshi
   ```

   旧版 Homebrew 没有 `brew trust` 时，不运行授信命令。不关闭全局信任检查，不使用 `sudo brew`。

3. 检查安装的发布版本和 CLI 行为。

   ```sh
   brew info local/zenshi/zenshi
   command -v zenshi
   zenshi --help
   zenshi --version
   zenshi plugin list
   ```

`plugin list` 可用于离线冒烟检查，不需要调用模型。不要为验证安装而执行需要凭据或会更改工作区的命令。

### 发布版本与 CLI 版本不同

`v0.1.15` 和 `v0.1.20` 的 CLI 都自报 `0.1.0`。本 Tap 保留上游输出。用 `brew info local/zenshi/zenshi` 查看已安装的发布版本。

## 更新本地 Tap

Homebrew 使用独立的 Git 克隆。修改原目录不会立即更新 Tap。先在原目录生成并审查公式，再提交；然后更新 Homebrew 的克隆。

```sh
git -C "$(brew --repo local/zenshi)" pull --ff-only
brew outdated --formula local/zenshi/zenshi
HOMEBREW_NO_AUTO_UPDATE=1 brew upgrade local/zenshi/zenshi
brew test local/zenshi/zenshi
brew info local/zenshi/zenshi
zenshi plugin list
```

指定公式的 `brew outdated` 在发现有新版时会返回 `1`。请核对它列出的版本，再执行 `brew upgrade`。

如果发布版本没变但需要重新安装，用 `brew reinstall local/zenshi/zenshi`。不要直接编辑 Homebrew 克隆中的公式，以免阻塞下一次快进更新。

## 维护公式

在本仓库根目录运行。不传版本时选择上游最新稳定版；`--version` 接受 `X.Y.Z` 或 `vX.Y.Z`，但拒绝低于现有公式的版本。

默认方式：

```sh
./scripts/update.sh --help
./scripts/update.sh --dry-run
./scripts/update.sh
python3 -B -m unittest discover -s tests
ruby -c Formula/zenshi.rb
git diff -- Formula/zenshi.rb
```

可选方式：仅在希望通过已授权的 GitHub CLI 读取 release 元数据时，使用 `--gh`；不需要先后运行两种方式。

```sh
./scripts/update.sh --gh --dry-run
./scripts/update.sh --gh
```

固定版本时先用 `./scripts/update.sh --version v0.1.20 --dry-run` 审查，再去掉 `--dry-run` 生成。如果当前公式版本更高，脚本会拒绝降级；旧版验证见下节。

默认通过无 token 的 curl 获取官方 release 元数据。`--gh` 仅改用已授权的 GitHub CLI 读取发布元数据，需要本机已安装并完成授权的 `gh`；脚本不会自动切换获取方式。遇到 API 限流时，等待配额重置后重试。

无论是否使用 `--gh`，归档及对应 `.sha256` 仍通过 curl 下载，并核对 API digest 和校验文件这两项校验，再检查归档结构、运行 CLI 的 `plugin list`、检查公式的 Ruby 语法。`--dry-run` 不改公式，但仍会联网、下载并执行上述检查。CLI 在临时 HOME 和 XDG 目录中运行；这不是沙盒，执行的仍是已校验的上游代码，需自行判断是否信任。模板 `scripts/zenshi.rb.in` 使用 `@VERSION@`、`@SHA256@`，输出为 `Formula/zenshi.rb`。不要手填未核对的 SHA256，也不要改上游源码。

官方 `v0.1.20` 下载地址如下。

- [CLI 归档](https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.20/zenshi-sidecar-0.1.20.tar.gz)
- [SHA256 文件](https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.20/zenshi-sidecar-0.1.20.tar.gz.sha256)

### 对比旧版与新版

只在专用、隔离的 Homebrew 测试环境中运行以下步骤；本节命令不会替你创建隔离的 Homebrew。确保 `brew` 指向该实例，且没有已安装的 Zenshi。原仓库保留不动：从空目录仅复制 `scripts/`，不复制最新版公式，避免触发脚本的拒绝降级检查。

```sh
TEST_TAP="$(mktemp -d "${TMPDIR:-/tmp}/zenshi-tap-check.XXXXXX")"
cp -R scripts "$TEST_TAP/scripts"
cd "$TEST_TAP"
./scripts/update.sh --version 0.1.15
git init -q
git add scripts Formula/zenshi.rb
git commit -m "test: prepare zenshi 0.1.15"
brew tap local/zenshi-check "file://$TEST_TAP"
```

阅读公式，按安装章节说明在需要时授信 `local/zenshi-check/zenshi`，然后安装并记录结果：

```sh
brew install --formula local/zenshi-check/zenshi
brew info local/zenshi-check/zenshi
zenshi --help
zenshi plugin list

./scripts/update.sh --version 0.1.20 --dry-run
./scripts/update.sh --version 0.1.20
git diff -- Formula/zenshi.rb
```

维护者审查公式差异及校验结果后，在本地提交公式，再快进同步测试 Tap：

```sh
git add Formula/zenshi.rb
git commit -m "test: upgrade zenshi to 0.1.20"
UPGRADE_COMMIT="$(git rev-parse HEAD)"
git -C "$(brew --repo local/zenshi-check)" pull --ff-only
brew outdated --formula local/zenshi-check/zenshi
HOMEBREW_NO_AUTO_UPDATE=1 brew upgrade local/zenshi-check/zenshi
brew test local/zenshi-check/zenshi
brew info local/zenshi-check/zenshi
zenshi --help
zenshi plugin list
```

分别记录命令退出码、`brew info` 的安装版本和真实 `plugin list` 输出。不要把 CLI 的 `--version` 输出当作发布版本或安装升级成功的证据。

## 回退到上游历史版本（含被跳过的补丁版本）

公共 Tap 的 `main` 永远只跟踪最新稳定版，不补齐所有跳过的补丁版本。这与 Homebrew 官方和多版本高星 Tap 的做法一致：`@版本` 多版本文件只留给上游仍在维护的版本线或发行通道（如 `beta`/`lts`），不按单个补丁号建文件（官方说明见 `https://docs.brew.sh/Versions`）。

如果上游历史是 1 → 3（跳过了 2），想回到 2，Git 提交历史里没有 2 的配方，不能只靠 `git revert` 或 `brew extract`。只要上游 GitHub 还保留版本 2 的安装包，用 `--local-version` 在本机生成版本 2 的配方安装即可，远端 `main` 不受影响。

### 桌面 Cask 本地回退（例如回到 0.1.43）

```bash
TAP_DIR="$(brew --repo hyyzzz111//zenshi)"
# 先确认本地 Tap 工作区干净；在本地生成 0.1.43 的 Cask（写入该本地 Tap 的 Casks/zenshi-desktop.rb）
git -C "$TAP_DIR" status --short
./scripts/update.sh --gh --desktop --local-version 0.1.43 --tap-dir "$TAP_DIR"

HOMEBREW_NO_AUTO_UPDATE=1 brew uninstall --cask zenshi-desktop
HOMEBREW_NO_AUTO_UPDATE=1 brew install --cask "$TAP_DIR/Casks/zenshi-desktop.rb"
brew pin --cask zenshi-desktop
```

注意：
- 必须加 `HOMEBREW_NO_AUTO_UPDATE=1`，否则 `brew install` 可能先把 Tap 同步回远端 `main`。
- Cask 文件路径必须位于某个 Tap 目录内（上面示例满足），因为 Cask 要通过 `self.cask.tap.path` 找到同 Tap 的 `scripts/prepare-local.py`；使用独立 `--tap-dir` 目录时脚本会自动带上这两个辅助脚本，需先提交该目录文件、把它注册为本地 Tap（`git init`、提交后用 `brew tap 用户名/本地名 路径`）并按 Homebrew 7 提示执行 `brew trust 用户名/本地名` 信任。
- 同一个 App 路径（`Zenshi.app`）不能同时被两个版本占用，安装旧版前需要先卸载当前版本。`brew pin --cask` 防止后续 `brew upgrade` 把它升回新版。

恢复公共 Tap 工作区并回到最新版：
```bash
git -C "$TAP_DIR" checkout -- Casks/zenshi-desktop.rb
brew unpin --cask zenshi-desktop
HOMEBREW_NO_AUTO_UPDATE=1 brew uninstall --cask zenshi-desktop
HOMEBREW_NO_AUTO_UPDATE=1 brew install --cask hyyzzz111/zenshi/zenshi-desktop
```

### CLI Formula 本地回退

不带 `--desktop` 时默认生成 `Formula/zenshi.rb`：
```bash
./scripts/update.sh --gh --local-version 0.1.39 --tap-dir /path/to/local/tap
HOMEBREW_NO_AUTO_UPDATE=1 brew install /path/to/local/tap/Formula/zenshi.rb
brew pin zenshi
```

`--local-version` 只放宽“拒绝低于当前发布版本”的检查和同版本只读元数据的捷径；下载、GitHub API `digest` SHA256 核对（CLI 另核对 `.sha256` 文件）、归档结构/版本校验、Ruby 语法检查和原子写入全部保留。它不能与 `--check-new`、`--force-refresh` 或 `--verify-only-static` 同用，也不要和 `--version` 混用。加 `--dry-run` 可只校验并打印差异而不写文件。

数据目录不会随回退降级。回退前建议自行备份 `~/.zenshi` 和 `~/Library/Application Support/Zenshi`，旧版本不一定能读取新版写入的数据格式。

### LTS 版本线 Cask（预留，当前全注释）

`scripts/zenshi-desktop-lts.rb.example` 是预留给未来 LTS 维护线的版本化 Cask 模板（例如 `cask "zenshi-desktop@1"`），当前所有非空行都以 `#` 注释，不会被 Homebrew 加载。里面按官方惯例预写了：
- `conflicts_with cask: "zenshi-desktop"`（与主包互斥，避免同时写入同一个 `Zenshi.app`）。
- 只跟踪对应维护线的 `livecheck`（启用时需按真实 tag 实测 regex）。
- 与主包一致的 `prepare-local.py` 安装钩子、`uninstall quit` 和不删除 `~/.zenshi` 用户记忆的 `zap`。

等上游正式维护 LTS 分支后，按文件头注释复制为 `Casks/zenshi-desktop@<版本线>.rb`、去掉注释并填入该线最新版本和 SHA256，同时补对应测试后再发布。

## 卸载、重装与恢复

卸载 CLI 后可重新安装。

```sh
brew uninstall local/zenshi/zenshi
brew install --formula local/zenshi/zenshi
```

可选：不再使用本地 Tap 时，在卸载 CLI 后移除 Tap。

```sh
brew untap local/zenshi
```

卸载公式不等于删除用户配置或凭据。恢复前备份自己的配置；不要通过删除整个用户目录排错。

需要恢复旧版时，不运行更新脚本降级。在源 Tap 仓库核对升级提交确实只包含预期升级，再用 `git revert` 撤销该提交并同步 Homebrew 的克隆。以下接续上节，`UPGRADE_COMMIT` 是当时记录并核验过的升级提交；日常 Tap 请换成对应源仓库、提交和 `local/zenshi/zenshi` 名称。

```sh
cd "$TEST_TAP"
git show "$UPGRADE_COMMIT" -- Formula/zenshi.rb
git revert --no-edit "$UPGRADE_COMMIT"
git -C "$(brew --repo local/zenshi-check)" pull --ff-only
```

确认 Tap 公式已恢复目标旧版后，显式卸载新版再从恢复后的公式安装。不要用 `brew upgrade` 执行降级，不使用 `--overwrite` 覆盖其他安装。

```sh
brew uninstall local/zenshi-check/zenshi
HOMEBREW_NO_AUTO_UPDATE=1 brew install --formula local/zenshi-check/zenshi
brew info local/zenshi-check/zenshi
zenshi plugin list
```

恢复前确保旧版归档仍可下载；卸载后若安装失败，CLI 会暂时不可用。这只恢复 CLI 包，不保证用户数据格式可逆。

## 常见故障

- **Tap 找不到公式或仍是旧版。** 检查 `git log -1`、`brew --repo local/zenshi` 和 Tap 克隆的 `git log -1`。确认源仓库已提交，再执行 `pull --ff-only`。若快进失败，先保存自己的修改并查清分叉原因，不使用 `reset --hard`。
- **Tap 指向错误路径。** 用 `git -C "$(brew --repo local/zenshi)" remote -v` 检查来源。需要重新绑定时，先卸载公式，再 `brew untap local/zenshi`，按安装步骤使用正确的 `file://` 地址重新添加。
- **命令不存在或运行了其他安装。** 用 `type -a zenshi` 和 `brew --prefix` 检查 PATH。按 Homebrew 的 `brew shellenv` 提示配置当前 shell；不要强制覆盖其他安装的文件。
- **Node.js 版本错误。** 检查 `brew list --versions node`、`node --version` 和公式依赖。不要用 `--ignore-dependencies` 绕过 Node.js 要求。
- **下载失败、404 或 SHA256 不匹配。** 检查版本、网络及官方 release。停止安装或更新；不要跳过校验，不把错误页当归档，也不将凭据写入脚本。
- **CLI 行为异常。** 先确认 `brew info` 和实际执行路径，再用 `--help`、`plugin list` 缩小范围。提交日志前移除 token、配置内容和个人路径。

## CI 与权限边界

CI 的基础检查命令是 `python3 -B -m unittest discover -s tests` 和 `ruby -c Formula/zenshi.rb`。实际安装、新旧版切换和 CLI 运行必须另记环境及结果，不能由单测通过推断。需要联网的更新检查不等同于离线单测。

[GitHub Actions](.github/workflows/update.yml) 计划在每小时第 7、37 分钟检查最新稳定版，也可手动运行。CLI 在 Linux 上运行 `./scripts/update.sh --gh --verify-only-static`。桌面版先用 `./scripts/update.sh --gh --desktop --check-new` 检查发布元数据：没有桌面 DMG 时跳过，同版本核对已记录的 SHA-256，只有新版输出版本号并触发 macOS 任务。

在 macOS 上用 `./scripts/update.sh --gh --desktop --dry-run` 预览更新。新版 DMG 下载并通过 SHA-256 校验后，脚本只读挂载，检查 `Zenshi.app` 的严格签名、Developer ID Application 证书、`dev.zenshi.desktop` 标识、版本、arm64 架构和 Gatekeeper 结果，不启动应用。仅有临时签名不能通过。当前未固定发布者的 Team ID。

只有发布任务持有 `contents: write`，仅提交校验成功的 `Formula/zenshi.rb` 或 `Casks/zenshi-desktop.rb` 到默认分支。桌面版验证失败时任务报错，保留原 Cask，不阻止已验证的 CLI 更新。反过来也一样。
