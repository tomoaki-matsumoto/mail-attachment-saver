"""Register the bundled Mail Quick Action for the current user."""
from pathlib import Path
import plistlib
import shutil
import sys
import tempfile


WORKFLOW = "添付を日本語名で保存.workflow"
LEGACY_COMMAND = 'exec /usr/bin/open -g -a "$HOME/Applications/メール添付保存.app"'


def read_plist(path):
    with path.open("rb") as stream:
        return plistlib.load(stream)


def install(source, library):
    services = library / "Services"
    services.mkdir(parents=True, exist_ok=True)
    target = services / source.name
    if not target.exists() and not target.is_symlink():
        with tempfile.TemporaryDirectory(dir=services) as temporary:
            staged = Path(temporary) / source.name
            shutil.copytree(source, staged)
            staged.rename(target)
        return

    # An existing Quick Action may have been customized. Upgrade only our
    # original one-line launcher and leave every other file in place.
    conflict = ValueError(f"同名のサービスがあります。別の場所に退避してから、アプリを開き直してください。\n{target}")
    contents = target / "Contents"
    document = contents / "document.wflow"
    info = contents / "Info.plist"
    if any(p.is_symlink() for p in (target, contents, document, info)):
        raise conflict
    if not document.is_file() or not info.is_file():
        raise conflict
    expected_document = source / "Contents" / "document.wflow"
    try:
        if read_plist(info) != read_plist(source / "Contents" / "Info.plist"):
            raise conflict
        current = read_plist(document)
        expected = read_plist(expected_document)
        if current == expected:
            return
        expected["actions"][0]["action"]["ActionParameters"]["COMMAND_STRING"] = LEGACY_COMMAND
        if current != expected:
            raise conflict
    except plistlib.InvalidFileException as error:
        raise conflict from error
    with tempfile.TemporaryDirectory(dir=contents) as temporary:
        replacement = Path(temporary) / document.name
        shutil.copy2(expected_document, replacement)
        replacement.replace(document)


if __name__ == "__main__":
    try:
        install(Path(__file__).resolve().with_name(WORKFLOW), Path.home() / "Library")
    except (OSError, ValueError) as error:
        sys.exit(str(error))
