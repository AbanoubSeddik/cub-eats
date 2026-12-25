// Compiled into BOTH targets. Data the app (LiveActivityPlugin.updateWidget)
// writes to the App Group and the widget reads. No auth token, ever —
// only what the widget displays.

import Foundation

enum SharedConfig {
    static let appGroup = "group.com.cubeats.student"
    static let snapshotKey = "cubeats.widget.snapshot.v1"
    static let widgetKind = "CUBEatsOrderWidget"
    static let urlScheme = "cubeats"
    /// An "active" order the app hasn't refreshed for this long is treated
    /// as gone (the widget can't fetch it itself — it has no token).
    static let activeOrderMaxAge: TimeInterval = 3 * 60 * 60
}

struct WidgetSnapshot: Codable, Equatable {
    struct ActiveOrder: Codable, Equatable {
        var orderId: Int
        var orderNumber: String
        var restaurantName: String
        var dropOff: String
        var status: String
        var step: Int
        var readyAt: Int?
        var etaAt: Int?
    }

    struct LastRestaurant: Codable, Equatable {
        var restaurantId: Int
        var name: String
    }

    var activeOrder: ActiveOrder?
    var lastRestaurant: LastRestaurant?
    var updatedAt: Int

    /// The active order, unless the snapshot is too old to trust or the
    /// order already reached a final state.
    func currentOrder(now: Date) -> ActiveOrder? {
        guard let order = activeOrder else { return nil }
        if now.timeIntervalSince1970 - TimeInterval(updatedAt) > SharedConfig.activeOrderMaxAge { return nil }
        if order.step == OrderStep.delivered.rawValue || order.step == OrderStep.failed { return nil }
        return order
    }

    static func decode(_ data: Data) -> WidgetSnapshot? {
        try? JSONDecoder().decode(WidgetSnapshot.self, from: data)
    }
}

enum WidgetStore {
    static func load(defaults: UserDefaults? = UserDefaults(suiteName: SharedConfig.appGroup)) -> WidgetSnapshot? {
        guard let data = defaults?.data(forKey: SharedConfig.snapshotKey) else { return nil }
        return WidgetSnapshot.decode(data)
    }

    static func save(_ snapshot: WidgetSnapshot, defaults: UserDefaults? = UserDefaults(suiteName: SharedConfig.appGroup)) -> Bool {
        guard let defaults, let data = try? JSONEncoder().encode(snapshot) else { return false }
        defaults.set(data, forKey: SharedConfig.snapshotKey)
        return true
    }
}

/// cubeats://open?path=/orders/12 — the only deep links the app accepts,
/// from the widget and the Live Activity. Paths are allowlisted so a link
/// from anywhere else can't drive the web view to arbitrary URLs/JS.
enum DeepLink {
    private static let allowed: [NSRegularExpression] = [
        "^/restaurants$", "^/restaurants/[0-9]{1,10}$", "^/orders/[0-9]{1,10}$", "^/history$",
    ].map { try! NSRegularExpression(pattern: $0) }

    static func url(path: String) -> URL? {
        var components = URLComponents()
        components.scheme = SharedConfig.urlScheme
        components.host = "open"
        components.queryItems = [URLQueryItem(name: "path", value: path)]
        return components.url
    }

    static func order(_ id: Int) -> URL? { url(path: "/orders/\(id)") }
    static func restaurant(_ id: Int) -> URL? { url(path: "/restaurants/\(id)") }

    /// The in-app path for an incoming URL, or nil if it isn't ours/allowed.
    static func path(from url: URL) -> String? {
        guard url.scheme?.lowercased() == SharedConfig.urlScheme, url.host?.lowercased() == "open",
              let components = URLComponents(url: url, resolvingAgainstBaseURL: false),
              let path = components.queryItems?.first(where: { $0.name == "path" })?.value
        else { return nil }
        let range = NSRange(path.startIndex..., in: path)
        return allowed.contains { $0.firstMatch(in: path, range: range) != nil } ? path : nil
    }
}
