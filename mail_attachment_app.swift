import AppKit
import ApplicationServices

final class AppDelegate: NSObject, NSApplicationDelegate {
    private let setupKey = "didRegisterMailService"
    private let shortcutReviewKey = "didReviewServiceShortcut"
    private var worker: Process?

    func applicationDidFinishLaunching(_ notification: Notification) {
        let saveRequested = CommandLine.arguments.contains("--save")
        if saveRequested && UserDefaults.standard.bool(forKey: setupKey) {
            runModule("mail_attachments_service", setup: false)
        } else {
            runModule("install_mail_service", setup: true)
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication,
                                       hasVisibleWindows flag: Bool) -> Bool {
        // Repeated shortcut presses must not start another save.
        return false
    }

    private func runModule(_ module: String, setup: Bool) {
        let process = Process()
        process.executableURL = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/python3")
        process.arguments = ["-I", "-B", "-S", "-m", module]
        var environment = ProcessInfo.processInfo.environment
        environment.removeValue(forKey: "__PYVENV_LAUNCHER__")
        environment["MAIL_ATTACHMENTS_HOST_NAME"] = "メール添付保存"
        process.environment = environment
        let errors = Pipe()
        process.standardError = errors
        worker = process
        do {
            try process.run()
        } catch {
            showError(error.localizedDescription)
            return
        }
        DispatchQueue.global().async {
            let data = errors.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            DispatchQueue.main.async {
                if process.terminationStatus == 0 && setup {
                    NSUpdateDynamicServices()
                    UserDefaults.standard.set(true, forKey: self.setupKey)
                    self.guide()
                } else if process.terminationStatus != 0 && (setup || !data.isEmpty || process.terminationStatus != 1) {
                    // The save worker displays expected Mail errors itself.
                    let detail = String(decoding: data, as: UTF8.self)
                    self.showError(detail.isEmpty ? "保存処理を完了できませんでした。" : detail)
                    return
                }
                NSApp.terminate(nil)
            }
        }
    }

    private func shortcutGuidance() -> String {
        let manual = "キーは「システム設定」→「キーボード」→「キーボードショートカット」→「サービス」で変更できます。"
        let shortcut = MailServiceShortcut()
        do {
            var status = try shortcut.status()
            if status == .available && !UserDefaults.standard.bool(forKey: shortcutReviewKey) {
                let prompt = NSAlert()
                prompt.messageText = "メールで ⌥⌘S を使いますか？"
                prompt.informativeText = "「登録する」を選ぶと、メールで Option＋Command＋S を押して「添付を日本語名で保存」を実行できます。"
                prompt.addButton(withTitle: "登録しない")
                prompt.addButton(withTitle: "登録する")
                NSApp.activate(ignoringOtherApps: true)
                if prompt.runModal() == .alertSecondButtonReturn {
                    status = try shortcut.registerIfAvailable()
                    if status == .assigned { NSUpdateDynamicServices() }
                }
            }
            UserDefaults.standard.set(true, forKey: shortcutReviewKey)
            switch status {
            case .assigned: return "「添付を日本語名で保存」には ⌥⌘S が割り当てられています。"
            case .occupied(let name): return "⌥⌘S は「\(name)」に割り当てられています。"
            case .custom: return "このサービスには設定済みのショートカットがあります。" + manual
            case .available: return manual
            }
        } catch {
            return "ショートカットの設定を確認できませんでした。" + manual
        }
    }

    private func guide() {
        let trusted = AXIsProcessTrusted()
        let alert = NSAlert()
        alert.messageText = "メールに「添付を日本語名で保存」を登録しました"
        var instructions = """
        メールでメッセージを選び、「メール」→「サービス」→「添付を日本語名で保存」を選びます。表示されない場合はメールを開き直してください。

        メールの操作や「ダウンロード」への保存の許可を求められたら「許可」を選んでください。
        """
        if !trusted {
            instructions += "\n\nスレッド内で選んだメールを特定するには、システム設定の「プライバシーとセキュリティ」→「アクセシビリティ」（または「デバイスの制御とデータへのアクセス」）で「メール添付保存」をオンにしてください。"
            alert.addButton(withTitle: "権限を設定…")
            alert.addButton(withTitle: "あとで")
        } else {
            alert.addButton(withTitle: "完了")
        }
        instructions += "\n\n" + shortcutGuidance()
        alert.informativeText = instructions
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertFirstButtonReturn && !trusted {
            let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true]
            _ = AXIsProcessTrustedWithOptions(options as CFDictionary)
            if let settings = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility") {
                NSWorkspace.shared.open(settings)
            }
        }
    }

    private func showError(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "メール添付保存"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "OK")
        NSApp.activate(ignoringOtherApps: true)
        alert.runModal()
        NSApp.terminate(nil)
    }
}

@main
struct MailAttachmentApp {
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate) { app.run() }
    }
}
