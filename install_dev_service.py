"""Install a separately named Mail service for the existing ~/bin development app."""
from pathlib import Path
import plistlib
import shutil
import tempfile

from install_mail_service import LEGACY_COMMAND, WORKFLOW, install, read_plist


DEV_NAME = "添付を日本語名で保存（開発版）"


def install_dev(library):
    source = Path(__file__).resolve().with_name(WORKFLOW)
    with tempfile.TemporaryDirectory() as temp:
        workflow = Path(temp) / (DEV_NAME + ".workflow")
        shutil.copytree(source, workflow, ignore=shutil.ignore_patterns(".DS_Store"))
        info = workflow / "Contents/Info.plist"
        service = read_plist(info)
        service["NSServices"][0]["NSMenuItem"]["default"] = DEV_NAME
        info.write_bytes(plistlib.dumps(service, sort_keys=False))
        document = workflow / "Contents/document.wflow"
        actions = read_plist(document)
        actions["actions"][0]["action"]["ActionParameters"]["COMMAND_STRING"] = LEGACY_COMMAND
        document.write_bytes(plistlib.dumps(actions, sort_keys=False))
        install(workflow, library)


if __name__ == "__main__":
    app_info = Path.home() / "Applications/メール添付保存.app/Contents/Info.plist"
    if not app_info.is_file() or read_plist(app_info).get("CFBundleIdentifier") != "local.mailtools.attachment-saver":
        raise SystemExit("~/Applications/メール添付保存.app に開発用の起動アプリが必要です。")
    install_dev(Path.home() / "Library")
