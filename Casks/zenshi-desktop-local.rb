cask "zenshi-desktop-local" do
  version "0.1.24"
  sha256 "22132240c0a97f0f25a3a9e7b3c617f8b3936ab42a13bf00efd887d36292eff0"

  url "https://github.com/Zenshi-dev/zenshi/releases/download/v#{version}/Zenshi-#{version}-arm64-mac.zip"
  name "Zenshi (local signing)"
  desc "Personal opt-in Zenshi desktop build with local ad-hoc signing"
  homepage "https://github.com/Zenshi-dev/zenshi"

  depends_on arch: :arm64
  conflicts_with cask: "zenshi-desktop"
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
      Personal opt-in build. The installation result is printed after installation.
      Refresh this tap's local Cask before upgrading:
        /usr/bin/python3 "$(brew --repository #{self.cask.tap.name})/scripts/update.sh" --desktop-local
        HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask #{self.cask.tap.name}/zenshi-desktop-local
    EOS
  end
end
