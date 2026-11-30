"""v1.0 security: ./backup.sh --restore never extracts unsafe archive members."""
import io
import os
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(archive: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    return subprocess.run(["bash", str(ROOT / "backup.sh"), "--restore", str(archive)], capture_output=True, text=True,
                           timeout=60, env=env, cwd=ROOT)


def test_restore_rejects_traversal_and_links(tmp_path):
    evil = tmp_path / "evil.tar.gz"
    with tarfile.open(evil, "w:gz") as t:
        for name, data in [("ok.txt", b"ok"), ("../escape.txt", b"pwn"), ("/abs.txt", b"pwn")]:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
        link = tarfile.TarInfo("data/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    r = _run(evil)
    assert r.returncode != 0 and "Güvensiz arşiv" in r.stderr
    assert "../escape.txt" in r.stderr and "data/link" in r.stderr
    assert not (tmp_path.parent / "escape.txt").exists()


def test_restore_dry_run_lists_changes_of_a_clean_archive(tmp_path):
    ok = tmp_path / "ok.tar.gz"
    with tarfile.open(ok, "w:gz") as t:
        data = b"restored\n"
        ti = tarfile.TarInfo("./docs/__restore_probe__.txt")
        ti.size = len(data)
        t.addfile(ti, io.BytesIO(data))
    r = _run(ok)
    assert r.returncode == 0 and "__restore_probe__.txt (geri gelecek)" in r.stdout
    assert not (ROOT / "docs" / "__restore_probe__.txt").exists()  # dry run: nothing written
