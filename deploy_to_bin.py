#!/usr/bin/env python3
"""Test and deploy the Python files used by the installed Mail service."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


RUNTIME_FILES = ("mail_focus.py", "mail_attachments.py", "mail_attachments_service.py")


def deploy(source, destination):
    subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "-q", "test_mail_attachments"],
        cwd=source,
        check=True,
    )

    changed = []
    existing = []
    for name in RUNTIME_FILES:
        target = destination / name
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise SystemExit(f"通常のファイル以外は置き換えられません: {target}")
        if target.is_file():
            if target.read_bytes() == (source / name).read_bytes():
                continue
            existing.append(name)
        changed.append(name)

    if not changed:
        print(f"{destination} の実行用ファイルはすべてリポジトリ版と一致しています。")
        return

    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".mail-deploy-") as tmp:
        staging = Path(tmp)
        for name in changed:
            shutil.copy2(source / name, staging / name)
        if existing:
            backups = destination / "mail_service_backups"
            backups.mkdir(exist_ok=True)
            backup = Path(tempfile.mkdtemp(dir=backups, prefix="python-"))
            for name in existing:
                shutil.copy2(destination / name, backup / name)
            print(f"旧版の退避先: {backup}")
        for name in changed:
            (staging / name).replace(destination / name)
            print(f"反映: {destination / name}")


if __name__ == "__main__":
    deploy(Path(__file__).resolve().parent, Path.home() / "bin")
