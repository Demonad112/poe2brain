class Poe2brain < Formula
  desc "Path of Exile 2 game data, headless PoB2 calculations and MCP server"
  homepage "https://github.com/lifan-builds/poe2brain"
  url "https://files.pythonhosted.org/packages/a3/09/eb971a65a9d2b6a8c408059ae7afc8ce77d8c4602773b976816d4ce40c27/poe2brain-0.7.0-py3-none-any.whl", using: :nounzip
  version "0.7.0"
  sha256 "03430686f1af57887c7efd2f69d2c7cdcec5f3fb6e4cc2149dba27af133acd1d"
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
