import json

from backend import __version__

from .conftest import ROOT


def test_single_version_source():
    version = (ROOT / "VERSION").read_text().strip()
    manifest = json.loads((ROOT / "extension" / "manifest.json").read_text())
    assert __version__ == version
    # Chrome's "version" is numeric only; a pre-release label goes to "version_name" (e.g. 1.0.0 / 1.0.0-rc1)
    assert manifest.get("version_name", manifest["version"]) == version, "manifest version(_name) must match VERSION"
    assert version.startswith(manifest["version"]), "numeric manifest version must be the VERSION prefix"
