import Foundation

enum ShortcutStatus: Equatable {
    case available, assigned, custom
    case occupied(String)
}

struct MailServiceShortcut {
    var domain = "pbs"
    private let target = "(null) - 添付を日本語名で保存 - runWorkflowAsService"

    private func defaults(_ arguments: [String]) throws -> Data {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/defaults")
        process.arguments = arguments
        let output = Pipe()
        process.standardOutput = output
        try process.run()
        let data = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { throw CocoaError(.fileReadUnknown) }
        return data
    }

    private func preferences() throws -> [String: Any] {
        let data = try defaults(["export", domain, "-"])
        guard let prefs = try PropertyListSerialization.propertyList(from: data, format: nil)
                as? [String: Any] else { throw CocoaError(.propertyListReadCorrupt) }
        return prefs
    }

    private func entries(_ prefs: [String: Any]) throws -> [String: [String: Any]] {
        guard let raw = prefs["NSServicesStatus"] else { return [:] }
        guard let entries = raw as? [String: [String: Any]] else {
            throw CocoaError(.propertyListReadCorrupt)
        }
        return entries
    }

    private func status(in entries: [String: [String: Any]]) throws -> ShortcutStatus {
        for (key, entry) in entries where key != target {
            guard let value = entry["key_equivalent"] else { continue }
            guard let shortcut = value as? String else { throw CocoaError(.propertyListReadCorrupt) }
            if shortcut == "~@s" || shortcut == "@~s" {
                let parts = key.components(separatedBy: " - ")
                let name = parts.count >= 3 ? parts.dropFirst().dropLast().joined(separator: " - ") : key
                return .occupied(name)
            }
        }
        guard let value = entries[target]?["key_equivalent"] else { return .available }
        guard let shortcut = value as? String else { throw CocoaError(.propertyListReadCorrupt) }
        if shortcut.isEmpty { return .available }
        return shortcut == "~@s" || shortcut == "@~s" ? .assigned : .custom
    }

    func status() throws -> ShortcutStatus {
        try status(in: entries(preferences()))
    }

    // Read again after consent: the user may have changed a shortcut while
    // the dialog was open. Merge only our entry into the Services dictionary.
    func registerIfAvailable() throws -> ShortcutStatus {
        let prefs = try preferences()
        let services = try entries(prefs)
        let current = try status(in: services)
        guard current == .available else { return current }
        let entryKey = services.keys.first(where: { $0 == target }) ?? target
        var entry = services[entryKey] ?? [:]
        entry["enabled_services_menu"] = true
        entry["key_equivalent"] = "~@s"
        func xml(_ value: Any) throws -> String {
            let data = try PropertyListSerialization.data(fromPropertyList: value, format: .xml, options: 0)
            // Foundation's Process can decompose Japanese text in argv.
            // ASCII XML references preserve the exact plist keys across exec.
            let text = String(decoding: data, as: UTF8.self)
            return text.unicodeScalars.map {
                $0.isASCII ? String($0) : "&#\($0.value);"
            }.joined()
        }
        if prefs["ServicesShortcutsPresent"] as? Bool != true {
            _ = try defaults(["write", domain, "ServicesShortcutsPresent", "-bool", "true"])
        }
        _ = try defaults(["write", domain, "NSServicesStatus", "-dict-add", xml(entryKey), xml(entry)])
        let saved = try preferences()
        let savedEntries = try entries(saved)
        guard saved["ServicesShortcutsPresent"] as? Bool == true,
              savedEntries[target]?["key_equivalent"] as? String == "~@s",
              savedEntries[target]?["enabled_services_menu"] as? Bool == true else {
            throw CocoaError(.fileWriteUnknown)
        }
        return try status(in: savedEntries)
    }
}
