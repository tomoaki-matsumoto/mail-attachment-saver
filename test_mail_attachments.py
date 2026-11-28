import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

import mail_attachments as app
import mail_focus


def message(identifier, names=(), inline=False):
    mail = EmailMessage()
    mail["Subject"] = "同じ件名"
    mail.set_content("本文")
    for name in names:
        mail.add_attachment(b"test\x00\xff", maintype="application",
                            subtype="octet-stream", filename=name,
                            disposition="inline" if inline else "attachment")
    return dict(id=identifier, subject="同じ件名", received="2026/11/28 09:00:00",
                source=mail.as_string())


class FocusExtractionTests(unittest.TestCase):
    def test_missing_focus_and_focused_list_row_are_distinct(self):
        for initial in [None, 'row']:
            api = Mock()
            api.owned = []
            api.trusted.return_value = True
            api.create_app.return_value = 'app'
            attrs = {('app', 'AXFocusedUIElement'): initial, ('row', 'AXParent'): 'list'}
            api.attribute.side_effect = lambda node, key: attrs.get((node, key))
            api.text.side_effect = lambda node, key: 'Mail.messageList' if node == 'list' else ''
            with self.subTest(initial=initial), patch.object(mail_focus, 'Accessibility', return_value=api), \
                    patch.object(mail_focus.time, 'sleep'):
                if initial is None:
                    with self.assertRaises(mail_focus.FocusUnavailable):
                        mail_focus.focused_message(123)
                else:
                    self.assertIsNone(mail_focus.focused_message(123))
                api.close.assert_called_once()

    def test_mail_quote_control_is_ignored_but_email_links_remain(self):
        # Mail inserts this control as an ordinary link in the body's AX tree.
        tree = {
            'card': {'AXIdentifier': 'message_view', 'AXRole': 'AXGroup',
                     'children': ['header', 'web']},
            'header': {'AXIdentifier': 'message.header.content', 'AXRole': 'AXTextArea',
                       'AXValue': '\ufffc\nRe: 報告書'},
            'web': {'AXRole': 'AXWebArea', 'children': ['text', 'normal_link', 'quote_link']},
            'text': {'AXRole': 'AXStaticText', 'AXValue': '報告書を添付にて提出いたします。'},
            'normal_link': {'AXRole': 'AXLink', 'AXTitle': '補足資料', 'children': ['label']},
            'label': {'AXRole': 'AXStaticText', 'AXValue': '補足資料'},
            'quote_link': {'AXRole': 'AXLink', 'AXTitle': '送信者からのメッセージの続き/省略箇所を表示',
                           'children': ['quote_sender', 'quote_label']},
            'quote_sender': {'AXRole': 'AXStaticText', 'AXValue': '送信者からのメッセージの'},
            'quote_label': {'AXRole': 'AXStaticText', 'AXValue': '続き/省略箇所を表示'},
        }
        api = Mock()
        api.owned = []
        api.trusted.return_value = True
        api.create_app.return_value = 'app'
        api.attribute.side_effect = lambda node, key: {
            ('app', 'AXFocusedUIElement'): 'web', ('web', 'AXParent'): 'card'}.get((node, key))
        api.text.side_effect = lambda node, key: tree[node].get(key, '')
        api.children.side_effect = lambda node: tree[node].get('children', [])
        with patch.object(mail_focus, 'Accessibility', return_value=api):
            result = mail_focus.focused_message(123)
        self.assertEqual(result, {'header': '\ufffc\nRe: 報告書',
                                  'body': ['報告書を添付にて提出いたします。', '補足資料']})


class MessageSelectionTests(unittest.TestCase):
    def test_unavailable_focus_chooses_only_if_multiple_messages_have_attachments(self):
        first = message(1, ['原稿.pdf', '資料.pdf'])
        other = message(2, ['訂正.pdf'])
        empty = message(3)
        for items, answer, expected in [
                ([empty, first], '1', first),
                ([first, empty, other], '2', other)]:
            with self.subTest(count=len(items)), \
                    patch.object(app, 'selected_messages', return_value=items), \
                    patch.object(app, 'mail_focus', side_effect=mail_focus.FocusUnavailable), \
                    patch.object(app, 'run_osascript', return_value=answer) as chooser:
                self.assertEqual(app.mail_source(), expected['source'].encode())
                if len(items) == 2:
                    chooser.assert_not_called()
                else:
                    chooser.assert_called_once()
                    labels = chooser.call_args.args[1:]
                    self.assertEqual(len(labels), 2)
                    self.assertFalse(any('ID: 3' in label for label in labels))

    def choose(self, messages, answer="1\n"):
        with patch.object(app, "selected_messages", return_value=messages), \
                patch.object(app, "mail_focus", return_value=None), \
                patch.object(app, "run_osascript", return_value=answer) as chooser:
            result = app.mail_source()
        return result, chooser

    def test_no_selection_is_distinct_from_no_attachment(self):
        for messages, error in [([], "選択は0件"),
                                ([message(1), message(2)], "添付が見つかりません")]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.choose(messages)

    def test_thread_with_one_attachment_message_skips_dialog(self):
        attached = message(2, ["日本語.pdf", "資料.7z"])
        raw, chooser = self.choose([message(1), attached, message(3), message(4)])
        self.assertEqual(raw, attached["source"].encode("utf-8"))
        chooser.assert_not_called()

    def test_multiple_candidates_show_decoded_names_and_unique_ids(self):
        first = message(1, ["日本語.pdf"])
        second = message(3, ["別の資料.pdf"])
        raw, chooser = self.choose([first, message(2), second], "2\n")
        self.assertEqual(raw, second["source"].encode("utf-8"))
        labels = chooser.call_args.args[1:]
        self.assertEqual(len(labels), 2)
        self.assertIn("日本語.pdf", labels[0])
        self.assertIn("別の資料.pdf", labels[1])
        self.assertIn("ID: 1", labels[0])
        self.assertIn("ID: 3", labels[1])
        self.assertIn("2026/11/28 09:00:00", labels[0])

    def test_inline_named_attachment_is_candidate(self):
        attached = message(2, ["画像.png"], inline=True)
        raw, chooser = self.choose([message(1), attached])
        self.assertEqual(raw, attached["source"].encode("utf-8"))
        chooser.assert_not_called()

    def test_cancel_creates_no_output(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(app, "selected_messages", return_value=[
                    message(1, ["a.pdf"]), message(2, ["b.pdf"])]), \
                patch.object(app, "mail_focus", return_value=None), \
                patch.object(app, "run_osascript", return_value="\n"), \
                patch.object(app.sys, "argv", ["mail_attachments.py", "-o", directory]):
            with self.assertRaisesRegex(ValueError, "キャンセル"):
                app.main()
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_right_pane_selection_skips_chooser(self):
        first = message(1, ['original.pdf'])
        second = message(2, ['forward.pdf'])
        second['subject'] = 'Fwd: 同じ件名'
        focus = {'header': '\ufffc\nFwd: 同じ件名\n宛先: \ufffc', 'body': []}
        with patch.object(app, 'selected_messages', return_value=[first, second]), \
                patch.object(app, 'mail_focus', return_value=focus), \
                patch.object(app, 'run_osascript') as chooser:
            self.assertEqual(app.mail_source(), second['source'].encode('utf-8'))
            chooser.assert_not_called()

    def test_focused_reply_without_attachment_does_not_save_original(self):
        first = message(1, ['original.pdf'])
        second = message(2)
        second['subject'] = 'Re: 同じ件名'
        focus = {'header': '\ufffc\nRe: 同じ件名\n宛先: \ufffc', 'body': []}
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(app, 'selected_messages', return_value=[first, second]), \
                patch.object(app, 'mail_focus', return_value=focus), \
                patch.object(app.sys, 'argv', ['mail_attachments.py', '-o', directory]):
            with self.assertRaisesRegex(ValueError, '添付が見つかりません'):
                app.main()
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_same_subject_is_disambiguated_by_body(self):
        items = []
        for index, body in enumerate(['最初のメール本文です。添付を送ります。',
                                      '二番目のメール本文です。修正版を送ります。']):
            mail = EmailMessage()
            mail.set_content(body)
            item = message(index)
            item['source'] = mail.as_string()
            items.append(item)
        focus = {'header': '\ufffc\n同じ件名', 'body': ['二番目のメール本文です。修正版を送ります。']}
        self.assertEqual(app.focused_source(items, focus), items[1]['source'].encode('utf-8'))

    def test_later_reply_quoting_selected_message_is_not_selected(self):
        body = '先生\n報告書を添付にて提出いたします。\nよろしくお願いいたします。'
        original = EmailMessage()
        original.set_content(body)
        reply = EmailMessage()
        reply.set_content('受け取りました。\n' + body)
        reply.add_alternative('<div>受け取りました。</div><blockquote>' +
                              body.replace('\n', '<br>') + '</blockquote>', subtype='html')
        items = [message(1), message(2)]
        for item, mail in zip(items, [original, reply]):
            item['source'] = mail.as_string()
        focus = {'header': '同じ件名', 'body': body.splitlines()}
        self.assertEqual(app.focused_source(items, focus), items[0]['source'].encode('utf-8'))

    def test_html_metadata_and_styles_are_not_visible_body(self):
        mail = EmailMessage()
        mail.set_content('<html><head><title>メール</title><style>p { color:red; }</style></head>'
                         '<body><script>var hidden = 1;</script>'
                         '<p>報告書を添付にて提出いたします。</p></body></html>', subtype='html')
        item = message(1)
        item['source'] = mail.as_string()
        focus = {'header': '同じ件名', 'body': ['報告書を添付にて提出いたします。']}
        self.assertEqual(app.focused_source([item, message(2)], focus), item['source'].encode('utf-8'))

    def test_shared_visible_prefix_remains_ambiguous(self):
        items = []
        for ending in ['初版です。', '修正版です。']:
            mail = EmailMessage()
            mail.set_content('報告書を添付にて提出いたします。' + ending)
            item = message(len(items))
            item['source'] = mail.as_string()
            items.append(item)
        with self.assertRaisesRegex(ValueError, '一意に特定できません'):
            app.focused_source(items, {'header': '同じ件名',
                                      'body': ['報告書を添付にて提出いたします。']})

    def test_ambiguous_or_changed_focus_never_picks_arbitrarily(self):
        for subject in ['同じ件名', '別のスレッドの件名']:
            with self.subTest(subject=subject), self.assertRaisesRegex(ValueError, '一意に特定できません'):
                app.focused_source([message(1, ['a.pdf']), message(2, ['b.pdf'])],
                                   {'header': subject, 'body': []})

    def test_encoded_words_decode_to_same_display_and_saved_name(self):
        raw = (b'Content-Type: application/pdf\r\n'
               b'Content-Disposition: attachment; filename="=?UTF-8?B?5pel5pys?= '
               b'=?UTF-8?B?6KqeLnBkZg==?="\r\n'
               b'Content-Transfer-Encoding: base64\r\n\r\nYWJj\r\n')
        item = message(1)
        item["source"] = raw.decode("ascii")
        chosen, chooser = self.choose([item, message(2, ["other.pdf"])])
        self.assertIn("日本語.pdf", chooser.call_args.args[1])
        parts = list(app.attachments(BytesParser(policy=policy.default).parsebytes(chosen)))
        self.assertEqual(parts[0][0], "日本語.pdf")
        self.assertEqual(app.payload(parts[0][1], True), b"abc")

    def test_eml_saves_binary_and_duplicate_filenames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            eml = root / "message.eml"
            eml.write_text(message(1, ["資料.pdf", "資料.pdf"])["source"], encoding="utf-8")
            with patch.object(app.sys, "argv", ["mail_attachments.py", str(eml), "-o", directory]), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                app.main()
            folder = Path(output.getvalue().strip())
            self.assertEqual(folder.parent, root)
            self.assertTrue(folder.name.startswith('Mail-Attachments-'))
            self.assertEqual(sorted(path.name for path in folder.iterdir()),
                             ["資料 (2).pdf", "資料.pdf"])
            for path in folder.iterdir():
                self.assertEqual(path.read_bytes(), b"test\x00\xff")

    def test_single_attachment_saves_directly_and_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            eml = root / 'message.eml'
            eml.write_text(message(1, ['資料.pdf'])['source'], encoding='utf-8')
            existing = root / '資料.pdf'
            existing.write_bytes(b'existing file')
            for suffix in [2, 3]:
                with patch.object(app.sys, 'argv', ['mail_attachments.py', str(eml), '-o', directory]), \
                        contextlib.redirect_stdout(io.StringIO()) as output:
                    app.main()
                path = Path(output.getvalue().strip())
                self.assertEqual(path, root / f'資料 ({suffix}).pdf')
                self.assertEqual(path.read_bytes(), b'test\x00\xff')
            self.assertEqual(existing.read_bytes(), b'existing file')
            self.assertEqual(len(list(root.iterdir())), 4)
            self.assertTrue(all(path.is_file() for path in root.iterdir()))

    def test_failed_direct_write_removes_only_new_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            existing = root / '資料.pdf'
            existing.write_bytes(b'existing file')
            original_open = Path.open

            class FailedWrite:
                def __init__(self, handle):
                    self.handle = handle

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    self.handle.close()

                def write(self, data):
                    self.handle.write(data[:2])
                    raise OSError('disk full')

            def failing_open(path, *args, **kwargs):
                return FailedWrite(original_open(path, *args, **kwargs))

            with patch.object(Path, 'open', failing_open), self.assertRaisesRegex(OSError, 'disk full'):
                app.save_one(root, '資料.pdf', b'new data')
            self.assertEqual(list(root.iterdir()), [existing])
            self.assertEqual(existing.read_bytes(), b'existing file')

    def test_invalid_single_attachment_creates_no_output(self):
        with tempfile.TemporaryDirectory() as directory:
            eml = Path(directory) / "bad.eml"
            eml.write_text("Content-Disposition: attachment; filename=bad.pdf\n"
                           "Content-Transfer-Encoding: base64\n\n!invalid!\n")
            with patch.object(app.sys, "argv", ["mail_attachments.py", str(eml), "-o", directory]):
                with self.assertRaisesRegex(ValueError, "Base64"):
                    app.main()
            self.assertEqual(list(Path(directory).iterdir()), [eml])

    def test_invalid_second_attachment_removes_entire_output_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            eml = root / 'bad.eml'
            parsed = BytesParser(policy=policy.default).parsebytes(
                message(1, ['good.pdf', 'bad.pdf'])['source'].encode('utf-8'))
            list(app.attachments(parsed))[1][1].set_payload('!invalid!')
            eml.write_bytes(parsed.as_bytes())
            existing = root / 'keep.txt'
            existing.write_bytes(b'keep')
            with patch.object(app.sys, 'argv', ['mail_attachments.py', str(eml), '-o', directory]):
                with self.assertRaisesRegex(ValueError, 'Base64'):
                    app.main()
            self.assertEqual(set(root.iterdir()), {eml, existing})
            self.assertEqual(existing.read_bytes(), b'keep')

    def test_unsupported_attachment_is_still_a_candidate(self):
        outer = EmailMessage()
        outer.set_content("本文")
        nested = EmailMessage()
        nested.set_content("添付メール")
        outer.add_attachment(nested)
        item = message(1)
        item["source"] = outer.as_string()
        raw, chooser = self.choose([item, message(2, ["valid.pdf"])], "2\n")
        self.assertEqual(len(chooser.call_args.args[1:]), 2)
        self.assertIn(b"valid.pdf", raw)
        part = list(app.attachments(outer))[0][1]
        with self.assertRaisesRegex(ValueError, "複合形式"):
            app.payload(part, True)


if __name__ == "__main__":
    unittest.main()
