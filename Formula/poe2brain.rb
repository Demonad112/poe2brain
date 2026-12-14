class Poe2brain < Formula
  desc "Path of Exile 2 game data, headless PoB2 calculations and MCP server"
  homepage "https://github.com/lifan-builds/poe2brain"
  url "https://files.pythonhosted.org/packages/a2/d4/2ee06dea9f39849a737aa1fe4092ef5400477e34bb8a60cc39bb7ccfe9cd/poe2brain-0.7.1-py3-none-any.whl", using: :nounzip
  version "0.7.1"
  sha256 "b1e10636936c68d460982f6a6700fa8610de230ba98dc55f9940f9f991ff3f7b"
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
