class Zenshi < Formula
  desc "AI coding agent for the terminal"
  homepage "https://github.com/Zenshi-dev/zenshi"
  url "https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.48/zenshi-sidecar-0.1.48.tar.gz"
  sha256 "4bea52b357f84b46a1744b3b19bce8c527d50c3aa2747fec7a7f842a7bb12d5f"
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
