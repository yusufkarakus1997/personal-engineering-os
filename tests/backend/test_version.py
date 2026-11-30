import json

from backend import __version__

from .conftest import ROOT


def test_single_version_source():
    version = (ROOT / "VERSION").read_text().strip()
    manifest = json.loads((ROOT / "extension" / "manifest.json").read_text())
    assert __version__ == version
    assert manifest["version"] == version, "extension/manifest.json version must match VERSION"
