#!/usr/bin/env python3
"""Macの「メール」で選択した1通、または指定した.emlの添付を保存する。"""
import argparse
import base64
import binascii
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser

from mail_focus import FocusUnavailable, focused_message


def run_osascript(script, *args, language="AppleScript"):
    result = subprocess.run(
        ["/usr/bin/osascript", "-l", language, "-e", script, *args], capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", errors="replace").strip())
    return result.stdout.decode("utf-8")


def selected_messages():
    # Snapshot every source once, so a later selection change cannot change
    # which message is saved. JSON preserves MIME line breaks and Unicode.
    # The name "Mail" can also resolve to Apple's Mail Quick Look extension.
    script = '''const mail = Application("com.apple.mail");
    let messages = mail.selection();
    if (messages.length === 0) {
        mail.activate();
        messages = mail.selection();
        const viewers = mail.messageViewers();
        if (messages.length === 0 && viewers.length > 0 &&
            mail.windows.length > 0 &&
            mail.windows[0].id() === viewers[0].window().id()) {
            messages = viewers[0].selectedMessages();
        }
    }
    JSON.stringify(messages.map(function(message) {
        const source = message.source();
        if (typeof source !== "string" || source.length === 0)
            throw new Error("原文を取得できません。");
        const date = message.dateReceived();
        function pad(value) { return String(value).padStart(2, "0"); }
        return {id: message.id(), subject: message.subject(),
                received: date.getFullYear() + "/" + pad(date.getMonth() + 1) +
                    "/" + pad(date.getDate()) + " " + pad(date.getHours()) +
                    ":" + pad(date.getMinutes()) + ":" + pad(date.getSeconds()),
                source: source};
    }));'''
    return json.loads(run_osascript(script, language="JavaScript"))


def display_text(value):
    return " ".join(str(value).split())


def normalized(value):
    return ''.join(unicodedata.normalize('NFKC', str(value)).split())


class BodyText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in {'head', 'style', 'script'}:
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if tag in self.hidden:
            self.hidden.remove(tag)

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def focused_source(messages, focus):
    """Resolve a focused card only when its contents identify exactly one mail."""
    lines = {normalized(line) for line in focus['header'].splitlines()}
    matches = [message for message in messages
               if normalized(message['subject']) and normalized(message['subject']) in lines]
    if len(matches) > 1:
        # A later reply often quotes the complete text of an earlier message.
        # Compare the displayed beginning, not arbitrary substrings in quotes.
        # Keep short greeting/signature nodes when joining accessibility text.
        prefix = normalized(''.join(focus['body']))
        if len(prefix) >= 12:
            narrowed = []
            for message in matches:
                parsed = BytesParser(policy=policy.default).parsebytes(message['source'].encode('utf-8'))
                texts = []
                for part in parsed.walk():
                    if part.get_content_type() not in {'text/plain', 'text/html'} or part.get_filename():
                        continue
                    content = part.get_content()
                    if part.get_content_type() == 'text/html':
                        html = BodyText()
                        html.feed(content)
                        content = ''.join(html.text)
                    texts.append(normalized(content))
                if any(text.startswith(prefix) for text in texts):
                    narrowed.append(message)
            matches = narrowed
    if len(matches) != 1:
        raise ValueError('右側で選択したメッセージを一意に特定できません。'
                         'スレッド一覧で対象の1通を選択して再実行してください。')
    return matches[0]['source'].encode('utf-8')


def mail_focus():
    # Reactivation restores Mail's last focused pane after launching in Terminal.
    pid = int(run_osascript('''ObjC.import('AppKit');
        Application('com.apple.mail').activate();
        $.NSRunningApplication.runningApplicationsWithBundleIdentifier('com.apple.mail')
            .objectAtIndex(0).processIdentifier;''', language="JavaScript"))
    return focused_message(pid)


def mail_source():
    messages = selected_messages()
    if not messages:
        raise ValueError("選択は0件です。「メール」のメッセージ一覧で対象の行をクリックし、再実行してください。")
    if len(messages) > 1:
        try:
            focus = mail_focus()
        except FocusUnavailable:
            # Mail still supplies the thread selection when the active pane is unknown.
            focus = None
        if focus is not None:
            return focused_source(messages, focus)
    candidates = []
    for message in messages:
        raw = message["source"].encode("utf-8")
        parts = list(attachments(BytesParser(policy=policy.default).parsebytes(raw)))
        if parts:
            candidates.append((message, raw, parts))
    if not candidates:
        raise ValueError("添付が見つかりません。選択中のメールには保存対象の添付がありません。")
    if len(candidates) == 1:
        return candidates[0][1]

    choices = []
    for index, (message, raw, parts) in enumerate(candidates, 1):
        names = "、".join(display_text(name) for name, part in parts)
        choices.append(f'{index} | {display_text(message["received"])} | '
                       f'{display_text(message["subject"])} | '
                       f'添付{len(parts)}個: {names} | ID: {message["id"]}')
    # Pass labels as arguments, never as executable AppleScript text.
    script = '''on run choices
        tell application id "com.apple.mail"
            activate
            set answer to choose from list choices with prompt "添付を保存するメッセージを1通選んでください。" multiple selections allowed false empty selection allowed false
            if answer is false then return ""
            return word 1 of (item 1 of answer)
        end tell
    end run'''
    answer = run_osascript(script, *choices).strip()
    if not answer:
        raise ValueError("キャンセルしました。")
    index = int(answer) - 1
    if not 0 <= index < len(candidates):
        raise ValueError("選択したメッセージを特定できません。")
    return candidates[index][1]


def attachments(part):
    name = part.get_filename()
    if name or part.get_content_disposition() == "attachment":
        yield name or "attachment", part
    elif part.is_multipart():
        for child in part.iter_parts():
            yield from attachments(child)


def payload(part, from_mail):
    if part.is_multipart():
        raise ValueError("添付メールなどの複合形式には対応していません。")
    encoding = str(part.get("Content-Transfer-Encoding", "7bit")).strip().lower()
    if encoding == "base64":
        try:
            data = base64.b64decode(b"".join(part.get_payload().encode("ascii").split()),
                                    validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("添付のBase64データが不完全です。") from exc
    else:
        if from_mail:
            raise ValueError("Base64以外の添付は、メッセージソースを.emlに保存して指定してください。")
        if encoding not in {"7bit", "8bit", "binary", "quoted-printable"}:
            raise ValueError("未対応の転送エンコードです: " + encoding)
        data = part.get_payload(decode=True)
    if not data:
        raise ValueError("添付データが空です。メールで添付をダウンロードして再実行してください。")
    return data


def save_one(folder, name, data):
    # Treat names supplied by the sender as a single visible filename.
    name = re.sub(r'[/\\:\x00-\x1f\x7f]', "_", name).strip().lstrip(".") or "attachment"
    stem, ext = os.path.splitext(name)
    for number in range(1, 100000):
        ending = ("" if number == 1 else " (" + str(number) + ")") + ext
        if len(ending.encode("utf-8")) >= 250:
            raise ValueError("拡張子が長すぎます。")
        prefix = stem.encode("utf-8")[:255 - len(ending.encode("utf-8"))].decode("utf-8", "ignore")
        path = folder / (prefix + ending)
        try:
            handle = path.open("xb")
        except FileExistsError:
            continue
        try:
            with handle:
                handle.write(data)
        except BaseException:
            # A single attachment is saved directly in the destination, so
            # remove only the incomplete file created by this call.
            path.unlink()
            raise
        return path
    raise ValueError("同名の添付が多すぎます。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("eml", nargs="?", type=Path, help="省略するとMacの「メール」の選択を使用")
    parser.add_argument("-o", "--output", type=Path, default=Path.home() / "Downloads",
                        help="保存先（1個なら直接、複数なら新規フォルダ内。既定はDownloads）")
    args = parser.parse_args()
    if args.eml is None and sys.platform != "darwin":
        parser.error("Mac以外では.emlファイルを指定してください。")
    raw = args.eml.read_bytes() if args.eml else mail_source()
    message = BytesParser(policy=policy.default).parsebytes(raw)
    parts = list(attachments(message))
    if not parts:
        raise ValueError("添付が見つかりません。添付をダウンロードし、必要なら.emlを指定してください。")
    destination = args.output.expanduser()
    if len(parts) == 1:
        name, part = parts[0]
        path = save_one(destination, name, payload(part, args.eml is None))
        print(path)
        return
    folder = Path(tempfile.mkdtemp(prefix="Mail-Attachments-", dir=destination))
    try:
        for name, part in parts:
            save_one(folder, name, payload(part, args.eml is None))
    except BaseException:
        shutil.rmtree(folder)
        raise
    print(folder)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(str(error))
