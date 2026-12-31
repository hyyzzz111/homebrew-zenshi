cask "zenshi-desktop" do
  version "0.1.22"
  sha256 "05e754aadff0268ef777bf2de91f5a93477dfa8ff2031a59ae7333b1647a098b"

  url "https://github.com/Zenshi-dev/zenshi/releases/download/v#{version}/Zenshi-#{version}-arm64.dmg"
  name "Zenshi"
  desc "AI coding agent desktop app"
  homepage "https://github.com/Zenshi-dev/zenshi"

  if version.to_s == "0.1.22"
    disable! date: "2026-12-31", because: "fails strict macOS code signature verification"
  end

  depends_on arch: :arm64

  app "Zenshi.app"
end
