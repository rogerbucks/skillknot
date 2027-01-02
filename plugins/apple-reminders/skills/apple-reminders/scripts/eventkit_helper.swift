import EventKit
import Foundation

struct RequestPayload: Decodable {
    let action: String
    let lists: [String]?
    let state: String?
    let items: [MutationItem]?
    let targetUids: [String]?
    let createMissingLists: Bool?
}

struct MutationItem: Decodable {
    let uid: String?
    let list: String?
    let toList: String?
    let title: String?
    let notes: String?
    let clearNotes: Bool?
    let url: String?
    let clearUrl: Bool?
    let due: DueSpec?
    let clearDue: Bool?
    let priority: Int?
    let recurrence: RecurrenceSpec?
    let clearRecurrence: Bool?
    let completed: Bool?
}

struct DueSpec: Decodable {
    let year: Int
    let month: Int
    let day: Int
    let hour: Int?
    let minute: Int?
    let allDay: Bool
}

struct RecurrenceSpec: Decodable {
    let unit: String
    let interval: Int
}

struct ListRecord: Encodable {
    let id: String
    let title: String
    let openCount: Int
    let isDefault: Bool
}

struct ReminderRecord: Encodable {
    let uid: String
    let list: String
    let title: String
    let notes: String
    let url: String
    let completed: Bool
    let completionDate: String
    let due: String
    let allDay: Bool
    let dueEpoch: Double?
    let priority: Int
    let recurrence: String
}

struct ResponsePayload: Encodable {
    let ok: Bool
    let errorCode: String?
    let error: String?
    let lists: [ListRecord]?
    let reminders: [ReminderRecord]?
    let affected: Int?
}

func emit(_ payload: ResponsePayload) -> Never {
    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    if let data = try? encoder.encode(payload), let text = String(data: data, encoding: .utf8) {
        FileHandle.standardOutput.write(Data((text + "\n").utf8))
    } else {
        FileHandle.standardOutput.write(Data("{\"ok\":false,\"error\":\"encode_failed\"}\n".utf8))
    }
    Foundation.exit(payload.ok ? 0 : 1)
}

func fail(_ code: String, _ message: String) -> Never {
    emit(
        ResponsePayload(
            ok: false,
            errorCode: code,
            error: message,
            lists: nil,
            reminders: nil,
            affected: nil
        )
    )
}

func canonicalUid(_ item: EKCalendarItem) -> String {
    let raw = (item.calendarItemExternalIdentifier ?? item.calendarItemIdentifier).trimmingCharacters(
        in: .whitespacesAndNewlines
    )
    if raw.lowercased().hasPrefix("x-apple-reminder://") {
        return String(raw.dropFirst("x-apple-reminder://".count))
    }
    return raw
}

func requestRemindersAccess(_ store: EKEventStore) {
    let status = EKEventStore.authorizationStatus(for: .reminder)
    if status == .fullAccess {
        return
    }
    if status == .denied || status == .restricted {
        fail(
            "permission_denied",
            "macOS Reminders access is denied. Enable Reminders access for this host app in System Settings > Privacy & Security > Reminders."
        )
    }
    let sem = DispatchSemaphore(value: 0)
    nonisolated(unsafe) var grantedFlag = false
    nonisolated(unsafe) var authError: String?
    store.requestFullAccessToReminders { granted, err in
        grantedFlag = granted
        authError = err?.localizedDescription
        sem.signal()
    }
    if sem.wait(timeout: .now() + 30) == .timedOut {
        fail("permission_timeout", "Timed out waiting for macOS Reminders permission prompt.")
    }
    if !grantedFlag {
        fail(
            "permission_denied",
            authError ?? "macOS Reminders permission was not granted."
        )
    }
}

func fetchRemindersSync(_ store: EKEventStore, calendars: [EKCalendar]?) -> [EKReminder] {
    if let cals = calendars, cals.isEmpty {
        return []
    }
    let predicate = store.predicateForReminders(in: calendars)
    let sem = DispatchSemaphore(value: 0)
    nonisolated(unsafe) var fetched: [EKReminder] = []
    store.fetchReminders(matching: predicate) { items in
        fetched = items ?? []
        sem.signal()
    }
    if sem.wait(timeout: .now() + 20) == .timedOut {
        fail("fetch_timeout", "Timed out waiting for macOS Reminders fetch.")
    }
    return fetched
}

func formatDue(_ comps: DateComponents?) -> (String, Bool, Double?) {
    guard let comps = comps, let year = comps.year, let month = comps.month, let day = comps.day else {
        return ("", false, nil)
    }
    var cal = Calendar(identifier: .gregorian)
    cal.timeZone = comps.timeZone ?? TimeZone.current
    if let hour = comps.hour, let minute = comps.minute {
        var dc = DateComponents()
        dc.calendar = cal
        dc.timeZone = cal.timeZone
        dc.year = year
        dc.month = month
        dc.day = day
        dc.hour = hour
        dc.minute = minute
        dc.second = comps.second ?? 0
        let epoch = cal.date(from: dc)?.timeIntervalSince1970
        let text = String(format: "%04d-%02d-%02dT%02d:%02d", year, month, day, hour, minute)
        return (text, false, epoch)
    } else {
        var dc = DateComponents()
        dc.calendar = cal
        dc.timeZone = TimeZone.current
        dc.year = year
        dc.month = month
        dc.day = day
        dc.hour = 23
        dc.minute = 59
        dc.second = 59
        let epoch = cal.date(from: dc)?.timeIntervalSince1970
        let text = String(format: "%04d-%02d-%02d", year, month, day)
        return (text, true, epoch)
    }
}

func formatRecurrence(_ rules: [EKRecurrenceRule]?) -> String {
    guard let rule = rules?.first else {
        return ""
    }
    let unit: String
    switch rule.frequency {
    case .daily:
        unit = "day"
    case .weekly:
        unit = "week"
    case .monthly:
        unit = "month"
    case .yearly:
        unit = "year"
    @unknown default:
        unit = "custom"
    }
    let interval = max(1, rule.interval)
    if interval == 1 {
        switch unit {
        case "day": return "daily"
        case "week": return "weekly"
        case "month": return "monthly"
        case "year": return "yearly"
        default: return "custom"
        }
    }
    if interval == 2 && unit == "week" {
        return "biweekly"
    }
    return "every:\(interval):\(unit)"
}

func serializeReminder(_ item: EKReminder) -> ReminderRecord {
    let (dueText, allDay, dueEpoch) = formatDue(item.dueDateComponents)
    let iso = ISO8601DateFormatter()
    let compText = item.completionDate.map { iso.string(from: $0) } ?? ""
    return ReminderRecord(
        uid: canonicalUid(item),
        list: item.calendar?.title ?? "",
        title: item.title ?? "",
        notes: item.notes ?? "",
        url: item.url?.absoluteString ?? "",
        completed: item.isCompleted,
        completionDate: compText,
        due: dueText,
        allDay: allDay,
        dueEpoch: dueEpoch,
        priority: item.priority,
        recurrence: formatRecurrence(item.recurrenceRules)
    )
}

func applyDue(_ item: EKReminder, spec: DueSpec) {
    if let existing = item.alarms {
        for alarm in existing where alarm.absoluteDate != nil {
            item.removeAlarm(alarm)
        }
    }
    var dc = DateComponents()
    dc.calendar = Calendar(identifier: .gregorian)
    dc.year = spec.year
    dc.month = spec.month
    dc.day = spec.day
    if !spec.allDay, let hour = spec.hour, let minute = spec.minute {
        let tz = TimeZone.current
        dc.timeZone = tz
        dc.hour = hour
        dc.minute = minute
        dc.second = 0
        item.dueDateComponents = dc
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = tz
        if let fireDate = cal.date(from: dc) {
            item.addAlarm(EKAlarm(absoluteDate: fireDate))
        }
    } else {
        item.dueDateComponents = dc
    }
}

func clearDue(_ item: EKReminder) {
    item.dueDateComponents = nil
    if let existing = item.alarms {
        for alarm in existing where alarm.absoluteDate != nil {
            item.removeAlarm(alarm)
        }
    }
}

func applyRecurrence(_ item: EKReminder, spec: RecurrenceSpec) throws {
    if let rules = item.recurrenceRules {
        for rule in rules {
            item.removeRecurrenceRule(rule)
        }
    }
    let freq: EKRecurrenceFrequency
    switch spec.unit {
    case "day":
        freq = .daily
    case "week":
        freq = .weekly
    case "month":
        freq = .monthly
    case "year":
        freq = .yearly
    default:
        throw NSError(
            domain: "remctl",
            code: 2,
            userInfo: [NSLocalizedDescriptionKey: "Unsupported recurrence unit: \(spec.unit)"]
        )
    }
    let rule = EKRecurrenceRule(recurrenceWith: freq, interval: max(1, spec.interval), end: nil)
    item.addRecurrenceRule(rule)
}

func clearRecurrence(_ item: EKReminder) {
    if let rules = item.recurrenceRules {
        for rule in rules {
            item.removeRecurrenceRule(rule)
        }
    }
}

func findOrCreateCalendar(
    _ store: EKEventStore,
    byFoldedTitle: inout [String: EKCalendar],
    title: String,
    allowCreate: Bool
) throws -> EKCalendar {
    let key = title.precomposedStringWithCanonicalMapping.lowercased()
    if let existing = byFoldedTitle[key] {
        return existing
    }
    guard allowCreate else {
        throw NSError(
            domain: "remctl",
            code: 3,
            userInfo: [NSLocalizedDescriptionKey: "Apple Reminders list '\(title)' does not exist."]
        )
    }
    let cal = EKCalendar(for: .reminder, eventStore: store)
    cal.title = title
    if let defaultSource = store.defaultCalendarForNewReminders()?.source {
        cal.source = defaultSource
    } else if let fallbackSource = store.sources.first(where: {
        $0.sourceType == .calDAV || $0.sourceType == .local
    }) {
        cal.source = fallbackSource
    } else {
        throw NSError(
            domain: "remctl",
            code: 4,
            userInfo: [NSLocalizedDescriptionKey: "No writable Reminders source found in EventKit."]
        )
    }
    try store.saveCalendar(cal, commit: false)
    byFoldedTitle[key] = cal
    return cal
}

let inputData = FileHandle.standardInput.readDataToEndOfFile()
guard !inputData.isEmpty else {
    fail("bad_request", "Expected JSON request on stdin.")
}

let req: RequestPayload
do {
    req = try JSONDecoder().decode(RequestPayload.self, from: inputData)
} catch {
    fail("bad_request", "Invalid JSON payload: \(error.localizedDescription)")
}

let store = EKEventStore()
requestRemindersAccess(store)

let allCalendars = store.calendars(for: .reminder)
var calendarsByFolded: [String: EKCalendar] = [:]
for cal in allCalendars {
    let key = cal.title.precomposedStringWithCanonicalMapping.lowercased()
    if calendarsByFolded[key] == nil {
        calendarsByFolded[key] = cal
    }
}

func resolveRequestedCalendars(_ names: [String]?) -> [EKCalendar]? {
    guard let names = names else {
        return nil
    }
    var matched: [EKCalendar] = []
    var seenIds: Set<String> = []
    for name in names {
        let key = name.precomposedStringWithCanonicalMapping.lowercased()
        for cal in allCalendars where cal.title.precomposedStringWithCanonicalMapping.lowercased() == key {
            if !seenIds.contains(cal.calendarIdentifier) {
                seenIds.insert(cal.calendarIdentifier)
                matched.append(cal)
            }
        }
    }
    return matched
}

switch req.action {
case "lists":
    let allItems = fetchRemindersSync(store, calendars: allCalendars)
    var openCounts: [String: Int] = [:]
    for item in allItems where !item.isCompleted {
        if let cid = item.calendar?.calendarIdentifier {
            openCounts[cid, default: 0] += 1
        }
    }
    let defaultId = store.defaultCalendarForNewReminders()?.calendarIdentifier
    let records = allCalendars.map { cal in
        ListRecord(
            id: cal.calendarIdentifier,
            title: cal.title,
            openCount: openCounts[cal.calendarIdentifier, default: 0],
            isDefault: cal.calendarIdentifier == defaultId
        )
    }
    emit(
        ResponsePayload(
            ok: true,
            errorCode: nil,
            error: nil,
            lists: records,
            reminders: nil,
            affected: nil
        )
    )

case "query":
    let cals = resolveRequestedCalendars(req.lists)
    let items = fetchRemindersSync(store, calendars: cals)
    let state = (req.state ?? "open").lowercased()
    let filtered = items.filter { item in
        switch state {
        case "open": return !item.isCompleted
        case "completed": return item.isCompleted
        default: return true
        }
    }
    emit(
        ResponsePayload(
            ok: true,
            errorCode: nil,
            error: nil,
            lists: nil,
            reminders: filtered.map(serializeReminder),
            affected: nil
        )
    )

case "add":
    guard let specs = req.items, !specs.isEmpty else {
        fail("bad_request", "No items provided for add.")
    }
    let allowCreate = req.createMissingLists ?? false
    var created: [EKReminder] = []
    do {
        for spec in specs {
            guard let rawTitle = spec.title?.trimmingCharacters(in: .whitespacesAndNewlines),
                  !rawTitle.isEmpty
            else {
                fail("bad_request", "Reminder title cannot be empty.")
            }
            let cal: EKCalendar
            if let listName = spec.list, !listName.isEmpty {
                cal = try findOrCreateCalendar(
                    store,
                    byFoldedTitle: &calendarsByFolded,
                    title: listName,
                    allowCreate: allowCreate
                )
            } else if let defCal = store.defaultCalendarForNewReminders() {
                cal = defCal
            } else {
                fail("no_default_list", "No default Apple Reminders list is configured.")
            }
            let rem = EKReminder(eventStore: store)
            rem.calendar = cal
            rem.title = rawTitle
            if let notes = spec.notes, !notes.isEmpty {
                rem.notes = notes
            }
            if let rawUrl = spec.url, !rawUrl.isEmpty {
                guard let parsed = URL(string: rawUrl) else {
                    fail("bad_url", "Invalid URL: \(rawUrl)")
                }
                rem.url = parsed
            }
            if let due = spec.due {
                applyDue(rem, spec: due)
            }
            if let pri = spec.priority {
                rem.priority = pri
            }
            if let rec = spec.recurrence {
                try applyRecurrence(rem, spec: rec)
            }
            try store.save(rem, commit: false)
            created.append(rem)
        }
        try store.commit()
    } catch {
        fail("save_failed", error.localizedDescription)
    }
    emit(
        ResponsePayload(
            ok: true,
            errorCode: nil,
            error: nil,
            lists: nil,
            reminders: created.map(serializeReminder),
            affected: created.count
        )
    )

case "update":
    guard let specs = req.items, !specs.isEmpty else {
        fail("bad_request", "No items provided for update.")
    }
    let cals = resolveRequestedCalendars(req.lists)
    let existing = fetchRemindersSync(store, calendars: cals)
    var byUid: [String: EKReminder] = [:]
    for rem in existing {
        byUid[canonicalUid(rem)] = rem
    }
    let allowCreate = req.createMissingLists ?? false
    var updated: [EKReminder] = []
    do {
        for spec in specs {
            guard let uid = spec.uid, let rem = byUid[uid] else {
                fail("not_found", "Reminder UID not found in allowed lists: \(spec.uid ?? "")")
            }
            if let toList = spec.toList, !toList.isEmpty {
                rem.calendar = try findOrCreateCalendar(
                    store,
                    byFoldedTitle: &calendarsByFolded,
                    title: toList,
                    allowCreate: allowCreate
                )
            }
            if let newTitle = spec.title {
                let trimmed = newTitle.trimmingCharacters(in: .whitespacesAndNewlines)
                if trimmed.isEmpty {
                    fail("bad_request", "Reminder title cannot be empty.")
                }
                rem.title = trimmed
            }
            if spec.clearNotes == true {
                rem.notes = nil
            } else if let notes = spec.notes {
                rem.notes = notes
            }
            if spec.clearUrl == true {
                rem.url = nil
            } else if let rawUrl = spec.url {
                if rawUrl.isEmpty {
                    rem.url = nil
                } else {
                    guard let parsed = URL(string: rawUrl) else {
                        fail("bad_url", "Invalid URL: \(rawUrl)")
                    }
                    rem.url = parsed
                }
            }
            if spec.clearDue == true {
                clearDue(rem)
            } else if let due = spec.due {
                applyDue(rem, spec: due)
            }
            if let pri = spec.priority {
                rem.priority = pri
            }
            if spec.clearRecurrence == true {
                clearRecurrence(rem)
            } else if let rec = spec.recurrence {
                try applyRecurrence(rem, spec: rec)
            }
            if let comp = spec.completed {
                rem.isCompleted = comp
            }
            try store.save(rem, commit: false)
            updated.append(rem)
        }
        try store.commit()
    } catch {
        fail("save_failed", error.localizedDescription)
    }
    emit(
        ResponsePayload(
            ok: true,
            errorCode: nil,
            error: nil,
            lists: nil,
            reminders: updated.map(serializeReminder),
            affected: updated.count
        )
    )

case "delete":
    guard let uids = req.targetUids, !uids.isEmpty else {
        fail("bad_request", "No targetUids provided for delete.")
    }
    let cals = resolveRequestedCalendars(req.lists)
    let existing = fetchRemindersSync(store, calendars: cals)
    var byUid: [String: EKReminder] = [:]
    for rem in existing {
        byUid[canonicalUid(rem)] = rem
    }
    var removed: [ReminderRecord] = []
    do {
        for uid in uids {
            guard let rem = byUid[uid] else {
                fail("not_found", "Reminder UID not found in allowed lists: \(uid)")
            }
            removed.append(serializeReminder(rem))
            try store.remove(rem, commit: false)
        }
        try store.commit()
    } catch {
        fail("delete_failed", error.localizedDescription)
    }
    emit(
        ResponsePayload(
            ok: true,
            errorCode: nil,
            error: nil,
            lists: nil,
            reminders: removed,
            affected: removed.count
        )
    )

default:
    fail("bad_action", "Unknown action: \(req.action)")
}
