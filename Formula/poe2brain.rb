class Poe2brain < Formula
  desc "Path of Exile 2 game data, headless PoB2 calculations and MCP server"
  homepage "https://github.com/lifan-builds/poe2brain"
  url "https://files.pythonhosted.org/packages/b4/2a/2e5d8daaa83c42ca23231b78124d85e684394d53ce2d5943029076732a39/poe2brain-0.8.0-py3-none-any.whl", using: :nounzip
  version "0.8.0"
  sha256 "e17cd7070183e08e595e1dd36e42673dfbcb05b86a9516e342ba23605a2a994e"
  license "GPL-3.0-only"

  depends_on "python@3.13"
  depends_on "uv"

  def install
    system "uv", "venv", "--python", Formula["python@3.13"].opt_bin/"python3.13", libexec
    system "uv", "pip", "install", "--python", libexec/"bin/python", Dir["*.whl"].fetch(0)
    bin.install_symlink libexec/"bin/poe2", libexec/"bin/poe2brain-mcp"
    bin.install_symlink libexec/"bin/poe2" => "poe2brain"
  end

  test do
    ENV["POE2BRAIN_NO_UPDATE_CHECK"] = "1"
    assert_match version.to_s, shell_output("#{bin}/poe2brain --version")
    assert JSON.parse(shell_output("#{bin}/poe2 version --json"))["gamedata_db_ready"]
  end
end
