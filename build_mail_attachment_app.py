#!/usr/bin/env python3
"""Build the local permission host; installation is a separate step."""
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile


def main():
    root = Path(__file__).resolve().parent
    target = root / 'メール添付保存.app'
    if target.exists():
        raise SystemExit(f'既存のビルドを退避してから再実行してください: {target}')
    with tempfile.TemporaryDirectory(prefix='mail-app-build-', dir=root) as temp:
        app = Path(temp) / target.name
        contents = app / 'Contents'
        executable = contents / 'MacOS' / 'MailAttachmentSaver'
        resources = contents / 'Resources'
        executable.parent.mkdir(parents=True)
        resources.mkdir()
        info = {
            'CFBundleExecutable': executable.name,
            'CFBundleIdentifier': 'local.mailtools.attachment-saver',
            'CFBundleName': 'メール添付保存',
            'CFBundleDisplayName': 'メール添付保存',
            'CFBundlePackageType': 'APPL',
            'CFBundleInfoDictionaryVersion': '6.0',
            'CFBundleVersion': '1',
            'CFBundleShortVersionString': '1.0',
            'LSMinimumSystemVersion': '12.0',
            'LSUIElement': True,
            'NSAppleEventsUsageDescription':
                'メールで選択したメッセージを読み取り、その添付ファイルを保存します。',
        }
        (contents / 'Info.plist').write_bytes(plistlib.dumps(info))
        # Keep the permission host stable when the user's Python scripts change.
        # The app is a launcher for the same scripts used from Terminal.
        (resources / 'mail_attachments_service.py').write_text(
            'import runpy\nimport sys\n'
            f'sys.path.insert(0, {str(root)!r})\n'
            f'runpy.run_path({str(root / "mail_attachments_service.py")!r}, '
            "run_name='__main__')\n", encoding='utf-8')
        subprocess.run([
            '/usr/bin/xcrun', 'swiftc', '-O', '-module-cache-path', str(Path(temp) / 'modules'),
            '-framework', 'AppKit', '-framework', 'ApplicationServices',
            str(root / 'mail_attachment_app.swift'), '-o', str(executable),
        ], check=True)
        subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(app)], check=True)
        subprocess.run(['/usr/bin/codesign', '--verify', '--strict', str(app)], check=True)
        shutil.move(str(app), target)
    print(target)


if __name__ == '__main__':
    main()
