#!/usr/bin/env python3
"""Automator entry point: save selected Mail attachments and reveal the result."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys

import mail_attachments


def main():
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output):
            mail_attachments.main()
        saved = Path(output.getvalue().strip())
        if not saved.exists():
            raise ValueError('保存結果を確認できません。')
    except (OSError, ValueError) as error:
        subprocess.run([
            '/usr/bin/osascript', '-e',
            '''on run argv
                display alert "添付を日本語名で保存" message (item 1 of argv) as warning
            end run''', str(error)], check=False)
        return 1
    # Finder reveals a single saved attachment or the folder for multiple files.
    subprocess.run(['/usr/bin/open', '-R', str(saved)], check=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
