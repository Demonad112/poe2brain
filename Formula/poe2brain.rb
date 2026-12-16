class Poe2brain < Formula
  desc "Path of Exile 2 game data, headless PoB2 calculations and MCP server"
  homepage "https://github.com/lifan-builds/poe2brain"
  url "https://files.pythonhosted.org/packages/8c/8e/ebd7170160387697b78bde663791f5c599215abdffb19ebb3d097f74e3e8/poe2brain-0.9.0-py3-none-any.whl", using: :nounzip
  version "0.9.0"
  sha256 "7594bd4dc606b8ff66c25ce7792e416b3aab8786d51e5a905576d11812df3655"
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
