class Zenshi < Formula
  desc "AI coding agent for the terminal"
  homepage "https://github.com/Zenshi-dev/zenshi"
  url "https://github.com/Zenshi-dev/zenshi/releases/download/v0.1.22/zenshi-sidecar-0.1.22.tar.gz"
  sha256 "a591b855761b63cd219cb44541a47c4aa25dc9d57ee22db3cc67c03a5193fcd9"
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
