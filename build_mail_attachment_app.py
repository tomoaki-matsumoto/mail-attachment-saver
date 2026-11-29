#!/usr/bin/env python3
"""Build a relocatable universal macOS app from the official CPython package."""
import argparse
import hashlib
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import zipfile

from install_mail_service import WORKFLOW

ROOT = Path(__file__).resolve().parent
NAME = "メール添付保存"
PYTHON_VERSION = "3.14.10"
PYTHON_ABI = "3.14"
PACKAGE_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-macos11.pkg"
PACKAGE_SHA256 = "286c7018aa2730f6747ca433dccdc2b31be45f078a9ea0ffa44d5f06368fd2d7"
MODULES = ("mail_attachments", "mail_focus", "mail_attachments_service", "install_mail_service")
# Include all CJK codecs: MIME headers may name a codec only at runtime.
EXTENSIONS = """
_bisect _bz2 _codecs_cn _codecs_hk _codecs_iso2022 _codecs_jp _codecs_kr
_codecs_tw _ctypes _datetime _heapq _json _multibytecodec _posixsubprocess
_random _sha2 _socket _struct array binascii fcntl math pyexpat select unicodedata zlib
""".split()


def run(*args):
    subprocess.run(args, check=True)


def sign(path):
    run("/usr/bin/codesign", "--force", "--sign", "-", path)


def bundle_python(package, temp, contents):
    if not package:
        package = temp / "python.pkg"
        run("/usr/bin/curl", "--fail", "--location", "--silent", "--show-error",
            PACKAGE_URL, "-o", package)
    with package.open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != PACKAGE_SHA256:
        raise SystemExit(f"Python {PYTHON_VERSION} の公式パッケージとSHA-256が一致しません。")
    expanded = temp / "expanded"
    run("/usr/sbin/pkgutil", "--expand-full", package, expanded)
    prefix = expanded / "Python_Framework.pkg/Payload/Versions" / PYTHON_ABI
    stdlib = prefix / "lib" / f"python{PYTHON_ABI}"
    frameworks = contents / "Frameworks"
    frameworks.mkdir()
    resources = contents / "Resources"
    library = frameworks / f"libpython{PYTHON_ABI}.dylib"
    interpreter = contents / "MacOS/python3"
    # bin/python3 in the upstream framework is a trampoline to Python.app.
    shutil.copy2(prefix / "Resources/Python.app/Contents/MacOS/Python", interpreter)
    shutil.copy2(prefix / "Python", library)
    run("/usr/bin/install_name_tool", "-id", f"@rpath/{library.name}", library)
    run("/usr/bin/install_name_tool", "-change",
        f"/Library/Frameworks/Python.framework/Versions/{PYTHON_ABI}/Python",
        f"@executable_path/../Frameworks/{library.name}", interpreter)
    sign(library)
    sign(interpreter)
    for name in EXTENSIONS:
        # Some CPython modules are built into the interpreter itself.
        for extension in (stdlib / "lib-dynload").glob(f"{name}.*.so"):
            shutil.copy2(extension, frameworks / extension.name)
            sign(frameworks / extension.name)

    excluded = {"test", "tests", "site-packages", "ensurepip", "idlelib", "tkinter",
                "turtledemo", "venv", "__pycache__"}
    with zipfile.ZipFile(resources / "stdlib.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(stdlib.rglob("*.py")):
            relative = path.relative_to(stdlib)
            if not excluded.intersection(relative.parts) and not path.name.startswith("_sysconfigdata"):
                archive.write(path, relative)
    shutil.copy2(stdlib / "LICENSE.txt", resources / "Python-LICENSE.txt")
    shutil.copy2(expanded / "Python_Documentation.pkg/Payload/license.html",
                 resources / "Python-Third-Party-Licenses.html")
    # CPython resolves each entry relative to the ._pth beside its executable.
    # This also isolates imports from the current directory and user packages.
    (resources / "python3._pth").write_text("../Resources\n../Frameworks\n../Resources/stdlib.zip\n")
    interpreter.with_suffix("._pth").symlink_to("../Resources/python3._pth")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-pkg", type=Path, help="ダウンロード済みの公式Pythonパッケージ")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    parser.add_argument("--min-macos", default="13.0", help="最小対応macOSバージョン")
    args = parser.parse_args()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    target = output / (NAME + ".app")
    archive = output / (NAME + ".zip")
    if target.exists() or archive.exists():
        raise SystemExit("出力先に既存のビルドがあります。別の --output-dir を指定してください。")
    with tempfile.TemporaryDirectory(prefix=".mail-build-", dir=output) as work:
        temp = Path(work)
        app = temp / target.name
        contents = app / "Contents"
        executable = contents / "MacOS/MailAttachmentSaver"
        resources = contents / "Resources"
        executable.parent.mkdir(parents=True)
        resources.mkdir()
        info = {
            "CFBundleExecutable": executable.name,
            "CFBundleIdentifier": "local.mailtools.attachment-saver.standalone",
            "CFBundleName": NAME, "CFBundleDisplayName": NAME,
            "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleVersion": "4", "CFBundleShortVersionString": "2.1.1",
            "LSMinimumSystemVersion": args.min_macos, "LSUIElement": True,
            "NSAppleEventsUsageDescription": "メールで選択したメッセージを読み取り、添付を保存します。",
            "NSDownloadsFolderUsageDescription": "選択した添付をダウンロードフォルダに保存します。",
        }
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        bundle_python(args.python_pkg, temp, contents)
        for module in MODULES:
            shutil.copy2(ROOT / (module + ".py"), resources)
        shutil.copytree(ROOT / WORKFLOW, resources / WORKFLOW, ignore=shutil.ignore_patterns(".DS_Store"))
        slices = []
        for cpu in ("arm64", "x86_64"):
            binary = temp / cpu
            run("/usr/bin/xcrun", "swiftc", "-O", "-target", f"{cpu}-apple-macosx{args.min_macos}",
                "-module-cache-path", temp / "modules", ROOT / "mail_attachment_app.swift",
                ROOT / "mail_service_shortcut.swift", "-o", binary)
            slices.append(binary)
        run("/usr/bin/lipo", "-create", *slices, "-output", executable)
        sign(app)
        run("/usr/bin/codesign", "--verify", "--deep", "--strict", app)
        run(contents / "MacOS/python3", "-IBS", "-c",
            "import mail_attachments_service, install_mail_service; import encodings.iso2022_jp")
        run("/usr/bin/ditto", "-c", "-k", "--keepParent", app, temp / archive.name)
        app.rename(target)
        (temp / archive.name).rename(archive)
    print(target)
    print(archive)


if __name__ == "__main__":
    main()
