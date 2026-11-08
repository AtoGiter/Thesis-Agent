"""Download the Whisper speech model once (about 547 MiB) into ~/.thesis-agent/models/."""
from __future__ import annotations

import argparse
import os
import ssl
import sys
import urllib.error
import urllib.request
from pathlib import Path

URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin"
EXPECTED_SIZE = 574041195
DEFAULT_DEST = Path.home() / ".thesis-agent" / "models" / "ggml-large-v3-turbo-q5_0.bin"


def _ssl_context() -> ssl.SSLContext:
    # python.org builds of Python often lack root certificates; certifi (if installed) has them
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def main(argv: list[str] | None = None, opener=urllib.request.urlopen) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", default=URL)
    ap.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    ap.add_argument("--dry-run", action="store_true", help="show what would be downloaded, download nothing")
    args = ap.parse_args(argv)
    dest: Path = args.dest

    if args.dry_run:
        print(f"URL:    {args.url}\nTarget: {dest}\nSize:   {EXPECTED_SIZE} bytes")
        return 0
    if dest.exists() and dest.stat().st_size == EXPECTED_SIZE:
        print(f"The model is already downloaded ({dest}). Nothing to do.")
        return 0

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = Path(str(dest) + ".part")
    try:
        done = 0
        with opener(args.url, context=_ssl_context()) as resp, open(part, "wb") as out:
            while chunk := resp.read(1024 * 1024):
                out.write(chunk)
                done += len(chunk)
                print(f"\rDownloaded {done / 1048576:.0f} of {EXPECTED_SIZE / 1048576:.0f} MiB",
                      end="", flush=True)
        print()
        if done != EXPECTED_SIZE:
            print(f"Refusing the download: the file size is {done} bytes but {EXPECTED_SIZE} bytes "
                  "were expected. The partial file was deleted.", file=sys.stderr)
            return 1
        os.replace(part, dest)
    except (ssl.SSLCertVerificationError, urllib.error.URLError) as exc:
        reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
        if isinstance(reason, ssl.SSLCertVerificationError):
            print("\nThis Python cannot verify the website's security certificate, so the download was "
                  "stopped for your safety. Fix: run `pip install certifi` "
                  "(or `pip install -e \".[voice]\"`) and try again.", file=sys.stderr)
        else:
            print(f"\nThe download failed: {reason}. Check your internet connection and try again.",
                  file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"\nThe download failed: {exc}. Check your internet connection and try again.", file=sys.stderr)
        return 1
    finally:
        if part.exists():
            part.unlink()
    print(f"Saved the model to {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
