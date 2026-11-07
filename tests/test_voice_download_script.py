import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "download_whisper_model.py"


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def test_dry_run_prints_url_target_and_size_and_downloads_nothing(tmp_path):
    dest = tmp_path / "m.bin"
    r = run("--dry-run", "--dest", str(dest))
    assert r.returncode == 0
    assert "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin" in r.stdout
    assert str(dest) in r.stdout and "574041195" in r.stdout
    assert not dest.exists() and not Path(str(dest) + ".part").exists()


def test_existing_file_with_right_size_is_skipped(tmp_path):
    dest = tmp_path / "m.bin"
    with open(dest, "wb") as f:
        f.truncate(574041195)
    r = run("--dest", str(dest), "--url", "file:///does/not/exist")
    assert r.returncode == 0
    assert "already" in r.stdout.lower()


def test_wrong_size_is_refused_and_part_file_removed(tmp_path):
    src = tmp_path / "small.bin"
    src.write_bytes(b"x" * 100)
    dest = tmp_path / "m.bin"
    r = run("--dest", str(dest), "--url", src.as_uri())
    assert r.returncode != 0
    assert "size" in (r.stdout + r.stderr).lower()
    assert not dest.exists() and not Path(str(dest) + ".part").exists()


def test_certificate_error_gives_plain_message_and_nonzero_exit(tmp_path, capsys):
    import importlib.util
    import ssl

    spec = importlib.util.spec_from_file_location("dl", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def bad_opener(url, context=None):
        raise ssl.SSLCertVerificationError("bad cert")

    dest = tmp_path / "m.bin"
    assert mod.main(["--dest", str(dest)], opener=bad_opener) != 0
    err = capsys.readouterr().err
    assert "pip install certifi" in err and "certificate" in err
    assert not dest.exists() and not Path(str(dest) + ".part").exists()
