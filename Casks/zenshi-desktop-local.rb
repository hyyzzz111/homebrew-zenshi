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

  caveats do
    <<~EOS
      Personal opt-in build: the upstream app is patched and ad-hoc signed locally.
      Refresh this tap's local Cask before upgrading:
        /usr/bin/python3 "$(brew --repository #{self.cask.tap.name})/scripts/update.sh" --desktop-local
        HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_FROM_API=1 brew upgrade --cask zenshi-desktop-local
      In-app automatic updates are disabled. This does not grant macOS trust or bypass Gatekeeper.
    EOS
  end
end
