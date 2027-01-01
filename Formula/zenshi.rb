class Zenshi < Formula
  desc "AI coding agent for the terminal"
  homepage "https://github.com/Zenshi-dev/zenshi"
  url "https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.39/zenshi-sidecar-0.1.39.tar.gz"
  sha256 "a4385df24550aad2803440b27063fbefde3dcc1498e0556054ad9d0dbab4c079"
  license "Apache-2.0"

  livecheck do
    url :stable
    regex(/^v?(\d+\.\d+\.\d+)$/i)
    strategy :github_latest
  end

  depends_on "node"

  def install
    cli_root = buildpath/"cli"
    cli_root = buildpath unless cli_root.directory?
    libexec.install cli_root/"package.json", cli_root/"dist"
    (bin/"zenshi").write_env_script libexec/"dist/bin.js",
                                  PATH: "#{formula_opt_bin("node")}:$PATH"
  end

  test do
    assert_equal "No CLI-installed plugins yet. Try: zenshi plugin discover\n",
                 shell_output("#{bin}/zenshi plugin list")
  end
end
