class Zenshi < Formula
  desc "AI coding agent for the terminal"
  homepage "https://github.com/Zenshi-dev/zenshi"
  url "https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.23/zenshi-sidecar-0.1.23.tar.gz"
  sha256 "6a9315840d2b5ec987fe0e7c45c572648b854998bbe701fa22c830258764ef7d"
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
