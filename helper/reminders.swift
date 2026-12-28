// One JSON request on standard input, one JSON answer on standard output.
// The protocol is described in haushalt/bridge.py. An existing reminder is changed or
// removed only if both its list and its marker are those of the request. There is no
// bulk delete and no removal of a list.
import EventKit
import Foundation

let markerPrefix = "haushalt-tool://r/"
let store = EKEventStore()

struct Failure: Error {
    let code: String
    let message: String
    init(_ code: String, _ message: String = "") {
        self.code = code
        self.message = message
    }
}

func reply(_ answer: [String: Any]) {
    let data = try! JSONSerialization.data(withJSONObject: answer)
    FileHandle.standardOutput.write(data)
}

func marker(of reminder: EKReminder) -> String? {
    if let url = reminder.url?.absoluteString, url.hasPrefix(markerPrefix) {
        return url
    }
    let lines = (reminder.notes ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        .components(separatedBy: .newlines)
    let last = (lines.last ?? "").trimmingCharacters(in: .whitespaces)
    return last.hasPrefix(markerPrefix) ? last : nil
}

/// Asks macOS where it has not been asked yet; macOS asks the person once.
func ensureAccess() throws {
    if EKEventStore.authorizationStatus(for: .reminder) == .notDetermined {
        let answered = DispatchSemaphore(value: 0)
        store.requestFullAccessToReminders { _, _ in answered.signal() }
        answered.wait()
        store.reset()  // else the lists stay unseen, and a second list would be made
    }
    guard EKEventStore.authorizationStatus(for: .reminder) == .fullAccess else {
        throw Failure("no_access")
    }
}

func text(_ request: [String: Any], _ key: String) throws -> String {
    guard let value = request[key] as? String else { throw Failure("failed", "missing \(key)") }
    return value
}

func list(_ identifier: String) -> EKCalendar? {
    store.calendars(for: .reminder).first { $0.calendarIdentifier == identifier }
}

/// The list with this identifier, else a new one. Never one found by its name.
func ensureList(_ identifier: String?, title: String) throws -> String {
    if let identifier, let found = list(identifier) {
        return found.calendarIdentifier
    }
    let cloud = store.sources.first { $0.sourceType == .calDAV && $0.title == "iCloud" }
    guard let source = cloud ?? store.defaultCalendarForNewReminders()?.source else {
        throw Failure("failed", "no account to hold a list")
    }
    let calendar = EKCalendar(for: .reminder, eventStore: store)
    calendar.title = title
    calendar.source = source
    try store.saveCalendar(calendar, commit: true)
    return calendar.calendarIdentifier
}

func dueText(_ components: DateComponents?) -> Any {
    guard let parts = components, let year = parts.year, let month = parts.month,
        let day = parts.day
    else { return NSNull() }
    return String(
        format: "%04d-%02d-%02dT%02d:%02d", year, month, day, parts.hour ?? 9, parts.minute ?? 0)
}

func dayText(_ date: Date?) -> Any {
    guard let date else { return NSNull() }
    let parts = Calendar(identifier: .gregorian).dateComponents([.year, .month, .day], from: date)
    return String(format: "%04d-%02d-%02d", parts.year!, parts.month!, parts.day!)
}

func fetch(_ calendar: EKCalendar) throws -> [[String: Any]] {
    let answered = DispatchSemaphore(value: 0)
    var found: [EKReminder]?
    store.fetchReminders(matching: store.predicateForReminders(in: [calendar])) { reminders in
        found = reminders
        answered.signal()
    }
    answered.wait()
    // No answer is not an empty list.
    guard let reminders = found else { throw Failure("failed", "the list could not be read") }
    return reminders.map { reminder in
        [
            "id": reminder.calendarItemIdentifier,
            "title": reminder.title ?? "",
            "notes": reminder.notes ?? "",
            "url": reminder.url?.absoluteString ?? "",
            "due": dueText(reminder.dueDateComponents),
            "completed": reminder.isCompleted,
            "completed_on": dayText(reminder.completionDate),
        ]
    }
}

/// The reminder of the request, only if list and marker are the ones asked for.
func own(_ request: [String: Any], in calendar: EKCalendar) throws -> EKReminder {
    let wanted = try text(request, "marker")
    guard
        let reminder = store.calendarItem(withIdentifier: try text(request, "item")) as? EKReminder,
        reminder.calendar.calendarIdentifier == calendar.calendarIdentifier,
        marker(of: reminder) == wanted
    else { throw Failure("refused", "not the tool's reminder") }
    return reminder
}

func change(_ reminder: EKReminder, _ fields: [String: Any]) throws {
    if let title = fields["title"] as? String { reminder.title = title }
    if let notes = fields["notes"] as? String { reminder.notes = notes }
    if let url = fields["url"] as? String { reminder.url = URL(string: url) }
    if let due = fields["due"] as? String {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.calendar = Calendar(identifier: .gregorian)
        format.dateFormat = "yyyy-MM-dd'T'HH:mm"
        guard let date = format.date(from: due) else { throw Failure("failed", "bad due date") }
        reminder.dueDateComponents = Calendar(identifier: .gregorian).dateComponents(
            [.year, .month, .day, .hour, .minute], from: date)
        for alarm in reminder.alarms ?? [] { reminder.removeAlarm(alarm) }
        reminder.addAlarm(EKAlarm(absoluteDate: date))
    }
    if let completed = fields["completed"] as? Bool { reminder.isCompleted = completed }
}

func answer(_ request: [String: Any]) throws -> [String: Any] {
    let op = try text(request, "op")
    try ensureAccess()
    if op == "request_access" { return [:] }
    if op == "ensure_list" {
        return ["id": try ensureList(request["id"] as? String, title: try text(request, "title"))]
    }
    guard let calendar = list(try text(request, "list")) else { throw Failure("not_found") }
    switch op {
    case "fetch":
        return ["items": try fetch(calendar)]
    case "save":
        guard let fields = request["fields"] as? [String: Any] else {
            throw Failure("failed", "missing fields")
        }
        let reminder: EKReminder
        if request["item"] is String {
            reminder = try own(request, in: calendar)
        } else {
            reminder = EKReminder(eventStore: store)
            reminder.calendar = calendar
        }
        try change(reminder, fields)
        try store.save(reminder, commit: true)
        return ["id": reminder.calendarItemIdentifier]
    case "remove":
        try store.remove(try own(request, in: calendar), commit: true)
        return [:]
    default:
        throw Failure("failed", "unknown op \(op)")
    }
}

do {
    let input = FileHandle.standardInput.readDataToEndOfFile()
    guard let request = try JSONSerialization.jsonObject(with: input) as? [String: Any] else {
        throw Failure("failed", "not a request")
    }
    var result = try answer(request)
    result["ok"] = true
    reply(result)
} catch let failure as Failure {
    reply(["ok": false, "error": failure.code, "message": failure.message])
} catch {
    reply(["ok": false, "error": "failed", "message": error.localizedDescription])
}
