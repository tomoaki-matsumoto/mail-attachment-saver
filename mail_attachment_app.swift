import AppKit
import ApplicationServices

// A normal application gives macOS a visible, grantable permission identity.
// Automator only opens this app; all Mail access occurs in its child process.
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var worker: Process?

    func applicationDidFinishLaunching(_ notification: Notification) {
        if CommandLine.arguments.contains("--request-access") {
            let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true]
            _ = AXIsProcessTrustedWithOptions(options as CFDictionary)
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
                NSApplication.shared.terminate(nil)
            }
            return
        }
        saveAttachments()
    }

    func applicationShouldHandleReopen(_ sender: NSApplication,
                                      hasVisibleWindows flag: Bool) -> Bool {
        // Ignore repeated shortcut presses until the current save has finished.
        return false
    }

    private func saveAttachments() {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        guard let script = Bundle.main.url(forResource: "mail_attachments_service",
                                          withExtension: "py") else {
            showFailure("保存処理が見つかりません。アプリを再インストールしてください。")
            return
        }
        process.arguments = ["-B", script.path]
        var environment = ProcessInfo.processInfo.environment
        environment["MAIL_ATTACHMENTS_HOST_NAME"] = "メール添付保存"
        process.environment = environment
        process.terminationHandler = { _ in
            DispatchQueue.main.async { NSApplication.shared.terminate(nil) }
        }
        worker = process
        do {
            try process.run()
        } catch {
            showFailure(error.localizedDescription)
        }
    }

    private func showFailure(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "メール添付保存"
        alert.informativeText = message
        alert.alertStyle = .warning
        alert.addButton(withTitle: "OK")
        NSApplication.shared.activate(ignoringOtherApps: true)
        alert.runModal()
        NSApplication.shared.terminate(nil)
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
