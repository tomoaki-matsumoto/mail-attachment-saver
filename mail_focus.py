"""Read the focused message in Apple Mail using macOS Accessibility.

Read-only: does not click, change the selection, or inspect other applications.
"""
import ctypes as C
import os
import time


class FocusUnavailable(Exception):
    """Mail has a selection but did not identify the active pane."""


class Accessibility:
    def __init__(self):
        self.cf = C.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        self.ax = C.CDLL('/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices')
        p = C.c_void_p

        def bind(lib, name, args, result):
            function = getattr(lib, name)
            function.argtypes, function.restype = args, result
            return function

        self.string = bind(self.cf, 'CFStringCreateWithCString', [p, C.c_char_p, C.c_uint32], p)
        self.get_string = bind(self.cf, 'CFStringGetCString', [p, p, C.c_long, C.c_uint32], C.c_bool)
        self.type_id = bind(self.cf, 'CFGetTypeID', [p], C.c_ulong)
        self.string_type = bind(self.cf, 'CFStringGetTypeID', [], C.c_ulong)()
        self.array_type = bind(self.cf, 'CFArrayGetTypeID', [], C.c_ulong)()
        self.count = bind(self.cf, 'CFArrayGetCount', [p], C.c_long)
        self.item = bind(self.cf, 'CFArrayGetValueAtIndex', [p, C.c_long], p)
        self.release = bind(self.cf, 'CFRelease', [p], None)
        self.create_app = bind(self.ax, 'AXUIElementCreateApplication', [C.c_int], p)
        self.copy = bind(self.ax, 'AXUIElementCopyAttributeValue', [p, p, C.POINTER(p)], C.c_int)
        self.trusted = bind(self.ax, 'AXIsProcessTrusted', [], C.c_bool)
        self.trusted_with_options = bind(self.ax, 'AXIsProcessTrustedWithOptions', [p], C.c_bool)
        self.dictionary = bind(self.cf, 'CFDictionaryCreate',
                               [p, C.POINTER(p), C.POINTER(p), C.c_long, p, p], p)
        self.owned = []

    def request_access(self):
        """Ask macOS to show permission guidance for this process's real host.

        This requests the system prompt; it does not grant permission. The keys
        and values are static framework constants, so no retain callbacks are
        needed for the short-lived options dictionary.
        """
        key = C.c_void_p.in_dll(self.ax, 'kAXTrustedCheckOptionPrompt')
        value = C.c_void_p.in_dll(self.cf, 'kCFBooleanTrue')
        options = self.dictionary(None, (C.c_void_p * 1)(key),
                                  (C.c_void_p * 1)(value), 1, None, None)
        try:
            self.trusted_with_options(options)
        finally:
            self.release(options)

    def attribute(self, element, name):
        key = self.string(None, name.encode(), 0x08000100)
        value = C.c_void_p()
        try:
            error = self.copy(element, key, C.byref(value))
        finally:
            self.release(key)
        if error:
            return None
        self.owned.append(value.value)
        return value.value

    def text(self, element, name):
        value = self.attribute(element, name)
        if not value or self.type_id(value) != self.string_type:
            return ''
        buffer = C.create_string_buffer(65536)
        if not self.get_string(value, buffer, len(buffer), 0x08000100):
            return ''
        return buffer.value.decode('utf-8')

    def children(self, element):
        value = self.attribute(element, 'AXChildren')
        if not value or self.type_id(value) != self.array_type:
            return []
        return [self.item(value, i) for i in range(self.count(value))]

    def close(self):
        for value in reversed(self.owned):
            self.release(value)


def focused_message(pid):
    """Return a focused card, None for the message list, or raise FocusUnavailable.

    Mail must be active: macOS does not expose its focused element otherwise.
    Owned CF objects stay alive through the entire traversal, then are released.
    """
    api = Accessibility()
    try:
        if not api.trusted():
            api.request_access()
            host = os.environ.get('MAIL_ATTACHMENTS_HOST_NAME')
            target = ('「' + host + '」を許可してください。' if host else
                      '実行元のアプリを許可してください。'
                      'ターミナルから実行する場合はターミナルが対象です。')
            raise ValueError('右側の選択を読むには、システム設定 → プライバシーとセキュリティ → '
                             '「デバイスの制御とデータへのアクセス」（旧称「アクセシビリティ」）で、'
                             + target +
                             '許可したら、メールに戻ってもう一度実行してください。')
        app = api.create_app(pid)
        api.owned.append(app)
        element = None
        for _ in range(10):
            element = api.attribute(app, 'AXFocusedUIElement')
            if element:
                break
            time.sleep(0.1)
        for _ in range(20):
            if not element:
                raise FocusUnavailable()
            identifier = api.text(element, 'AXIdentifier')
            if identifier == 'message_view':
                break
            if identifier == 'Mail.messageList':
                return None
            element = api.attribute(element, 'AXParent')
        else:
            raise FocusUnavailable()

        result = {'header': '', 'body': []}
        budget = [400, 6000]

        def visit(node, depth=0, in_body=False):
            if depth > 18 or budget[0] <= 0 or budget[1] <= 0:
                return
            budget[0] -= 1
            identifier = api.text(node, 'AXIdentifier')
            role = api.text(node, 'AXRole')
            in_body = in_body or identifier == '_MAIL_MESSAGE_BODY' or role == 'AXWebArea'
            if identifier == 'message.header.content':
                result['header'] = api.text(node, 'AXValue')
                return
            # Mail adds this control inside the web area. Its sender label is
            # accessibility text too, but neither label is part of the email.
            if role == 'AXLink':
                title = api.text(node, 'AXTitle')
                if '続き/省略箇所を表示' in title or 'Show quoted text' in title:
                    return
            if role in {'AXImage', 'AXButton', 'AXMenuButton'}:
                return
            if role == 'AXStaticText' and in_body:
                value = api.text(node, 'AXValue')
                if value.strip():
                    result['body'].append(value)
                    budget[1] -= len(value)
            for child in api.children(node):
                visit(child, depth + 1, in_body)

        visit(element)
        if not result['header']:
            raise ValueError('右側で選択したメッセージのヘッダを読み取れません。')
        return result
    finally:
        api.close()
