// Compile together with mail_service_shortcut.swift and run on macOS.
import Foundation

@main
struct ShortcutTests {
    static func main() throws {
        // defaults treats absolute path domains as plist files. Use their
        // canonical path so reads and writes address the same file.
        let dir = FileManager.default.temporaryDirectory.resolvingSymlinksInPath()
            .appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: dir) }
        let url = dir.appendingPathComponent("pbs.plist")
        let shortcut = MailServiceShortcut(domain: url.path)
        let target = "(null) - 添付を日本語名で保存 - runWorkflowAsService"
        let dev = "(null) - 添付を日本語名で保存（開発版） - runWorkflowAsService"
        func write(_ prefs: [String: Any]) throws {
            try PropertyListSerialization.data(fromPropertyList: prefs, format: .xml, options: 0).write(to: url)
        }
        func check(_ actual: ShortcutStatus, _ expected: ShortcutStatus) {
            precondition(actual == expected, "Expected \(expected), got \(actual)")
        }

        // Reading a clean profile, as when offering the shortcut, creates no setting.
        check(try shortcut.status(), .available)
        precondition(!FileManager.default.fileExists(atPath: url.path))
        check(try shortcut.registerIfAvailable(), .assigned)
        check(try shortcut.status(), .assigned)

        // An assignment made while the dialog was open must win.
        for chord in ["~@s", "@~s"] {
            try write(["NSServicesStatus": [dev: ["key_equivalent": chord]]])
            let before = try Data(contentsOf: url)
            check(try shortcut.registerIfAvailable(), .occupied("添付を日本語名で保存（開発版）"))
            let after = try Data(contentsOf: url)
            precondition(before == after)
        }
        try write(["NSServicesStatus": [target: ["key_equivalent": "@k"]]])
        check(try shortcut.registerIfAvailable(), .custom)
        let custom = try shortcut.status()
        check(custom, .custom)

        let other = ["key_equivalent": "@k"]
        try write(["unrelated": 42, "NSServicesStatus": [
            dev: other, target: ["enabled_context_menu": true]
        ]])
        check(try shortcut.registerIfAvailable(), .assigned)
        let data = try Data(contentsOf: url)
        let prefs = try PropertyListSerialization.propertyList(from: data, format: nil) as! [String: Any]
        let services = prefs["NSServicesStatus"] as! [String: [String: Any]]
        precondition((prefs["NSServicesStatus"] as! NSDictionary).count == 2)
        precondition(prefs["ServicesShortcutsPresent"] as? Bool == true && prefs["unrelated"] as? Int == 42)
        precondition(services[dev] as? [String: String] == other)
        precondition(services[target]?["enabled_context_menu"] as? Bool == true)
        precondition(services[target]?["enabled_services_menu"] as? Bool == true)
        precondition(services[target]?["key_equivalent"] as? String == "~@s")
        check(try shortcut.registerIfAvailable(), .assigned)
        let again = try Data(contentsOf: url)
        precondition(data == again)

        try write(["NSServicesStatus": "unexpected format"])
        do {
            _ = try shortcut.registerIfAvailable()
            preconditionFailure("Unexpected settings format must not be overwritten")
        } catch CocoaError.propertyListReadCorrupt {}
        print("Shortcut registration and conflict checks passed.")
    }
}
