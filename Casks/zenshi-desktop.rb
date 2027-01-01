cask "zenshi-desktop" do
  version "0.1.43"
  sha256 "94ec9b57fea1f972f63fa9690a3adf9a4b672b4a07fdbc616a035eb2b2621848"

  url "https://github.com/Zenshi-dev/zenshi/releases/download/v#{version}/Zenshi-#{version}-arm64-mac.zip"
  name "Zenshi"
  desc "AI coding agent desktop app"
  homepage "https://github.com/Zenshi-dev/zenshi"

  livecheck do
    url :url
    strategy :github_latest
  end

  depends_on arch: :arm64
  auto_updates false

  prepare_script = self.cask.tap.path.join("scripts/prepare-local.py")
  staged_app = staged_path.join("Zenshi.app")
  release_version = version.to_s
  tap_name = self.cask.tap.name
  preflight_steps do
    run "/usr/bin/python3",
        args: [prepare_script, staged_app, release_version],
        env: { "ZENSHI_HOMEBREW_TAP" => tap_name },
        must_succeed: true
  end

  app "Zenshi.app"

  uninstall quit: "dev.zenshi.desktop"

  # Keep ~/.zenshi (USER.md/AGENTS.md/MEMORY.md) because it is shared user memory.
  zap trash: [
    "~/Library/Application Support/Zenshi",
    "~/Library/Caches/Zenshi",
    "~/Library/Caches/dev.zenshi.desktop",
    "~/Library/Preferences/dev.zenshi.desktop.plist",
    "~/Library/HTTPStorages/dev.zenshi.desktop",
    "~/Library/WebKit/dev.zenshi.desktop",
    "~/Library/Saved Application State/dev.zenshi.desktop.savedState",
  ]
  local_notice_script = self.cask.tap.path.join("scripts/local-notice.py")
  install_mode_marker = staged_path.join(".zenshi-install-mode")
  installed_app = self.cask.config.appdir.join("Zenshi.app")
  postflight_steps do
    run "/usr/bin/python3",
        args: [local_notice_script, install_mode_marker, installed_app],
        print_stdout: true,
        must_succeed: true
  end

  caveats do
    <<~EOS
      The signature and patch result is printed after installation.
      Refresh this tap's Cask before upgrading:
        /usr/bin/python3 "$(brew --repository #{tap_name})/scripts/update.sh" --desktop && HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask #{tap_name}/zenshi-desktop
    EOS
  end
end
