// CUB Eats native bridge for Live Activities + the Home Screen widget.
// Registered in CUBBridgeViewController.capacitorDidLoad(); JS side is
// src/lib/liveActivity.ts (registerPlugin("CUBLiveActivity")).
//
// Methods (all resolve, never throw on "unsupported" — the JS side is a
// best-effort enhancement of the tracking screen):
//   startOrUpdateActivity({ orderId, attributes, state, staleDate? })
//       → { supported, enabled, activityId?, started?, pushToken? }
//   endActivity({ orderId, state?, dismissAfterSeconds? }) → { ended }
//   updateWidget({ activeOrder?, lastRestaurant? }) → { saved }
//   getPushToken({ orderId }) → { token? }
// Event: "pushToken" { orderId, token } whenever ActivityKit issues or
// rotates the activity's push token (the JS side registers it with the
// backend).

import Foundation
import Capacitor
import WidgetKit
#if canImport(ActivityKit)
import ActivityKit
#endif

@objc(LiveActivityPlugin)
public class LiveActivityPlugin: CAPPlugin, CAPBridgedPlugin {
    public let identifier = "LiveActivityPlugin"
    public let jsName = "CUBLiveActivity"
    public let pluginMethods: [CAPPluginMethod] = [
        CAPPluginMethod(name: "startOrUpdateActivity", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "endActivity", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "updateWidget", returnType: CAPPluginReturnPromise),
        CAPPluginMethod(name: "getPushToken", returnType: CAPPluginReturnPromise),
    ]

    /// Latest hex push token per order id.
    private var pushTokens: [Int: String] = [:]
    /// Orders whose token stream is already being observed.
    private var observedOrders: Set<Int> = []
    private let lock = NSLock()

    // MARK: - JSON helpers

    private func decode<T: Decodable>(_ type: T.Type, from object: JSObject?) throws -> T {
        guard let object else { throw PluginError.missing }
        let data = try JSONSerialization.data(withJSONObject: object as [String: Any], options: [])
        return try JSONDecoder().decode(T.self, from: data)
    }

    private enum PluginError: Error { case missing }

    private func hex(_ data: Data) -> String {
        data.map { String(format: "%02x", $0) }.joined()
    }

    private func setToken(_ token: String, for orderId: Int) {
        lock.lock(); pushTokens[orderId] = token; lock.unlock()
    }

    private func forget(_ orderId: Int) {
        lock.lock()
        pushTokens[orderId] = nil
        observedOrders.remove(orderId)
        lock.unlock()
    }

    private func token(for orderId: Int) -> String? {
        lock.lock(); defer { lock.unlock() }
        return pushTokens[orderId]
    }

    // MARK: - Live Activity

    @objc func startOrUpdateActivity(_ call: CAPPluginCall) {
        #if canImport(ActivityKit)
        guard #available(iOS 16.2, *) else {
            call.resolve(["supported": false, "enabled": false])
            return
        }
        guard ActivityAuthorizationInfo().areActivitiesEnabled else {
            call.resolve(["supported": true, "enabled": false])
            return
        }
        let attributes: OrderActivityAttributes
        let state: OrderActivityContentState
        do {
            attributes = try decode(OrderActivityAttributes.self, from: call.getObject("attributes"))
            state = try decode(OrderActivityContentState.self, from: call.getObject("state"))
        } catch {
            call.reject("Invalid Live Activity data", "INVALID_DATA", error)
            return
        }
        let staleDate = call.getInt("staleDate").map { Date(timeIntervalSince1970: TimeInterval($0)) }
        let content = ActivityContent(state: state, staleDate: staleDate)
        let orderId = attributes.orderId

        if let existing = Activity<OrderActivityAttributes>.activities.first(where: { $0.attributes.orderId == orderId }) {
            Task {
                await existing.update(content)
                self.observeTokens(existing)
                var result: [String: Any] = ["supported": true, "enabled": true, "activityId": existing.id, "started": false]
                if let token = self.token(for: orderId) { result["pushToken"] = token }
                call.resolve(result)
            }
            return
        }

        do {
            let activity: Activity<OrderActivityAttributes>
            do {
                // Push-to-update needs the Push Notifications entitlement
                // (paid Apple Developer Program). Without it the request
                // fails — fall back to a local-only activity, which the
                // app still updates from its WebSocket.
                activity = try Activity.request(attributes: attributes, content: content, pushType: .token)
            } catch {
                activity = try Activity.request(attributes: attributes, content: content, pushType: nil)
            }
            observeTokens(activity)
            call.resolve(["supported": true, "enabled": true, "activityId": activity.id, "started": true])
        } catch {
            call.reject("Could not start the Live Activity", "START_FAILED", error)
        }
        #else
        call.resolve(["supported": false, "enabled": false])
        #endif
    }

    #if canImport(ActivityKit)
    @available(iOS 16.2, *)
    private func observeTokens(_ activity: Activity<OrderActivityAttributes>) {
        let orderId = activity.attributes.orderId
        lock.lock()
        let alreadyObserved = observedOrders.contains(orderId)
        observedOrders.insert(orderId)
        lock.unlock()
        if alreadyObserved { return }
        Task { [weak self] in
            for await data in activity.pushTokenUpdates {
                guard let self else { return }
                let token = self.hex(data)
                self.setToken(token, for: orderId)
                self.notifyListeners("pushToken", data: ["orderId": orderId, "token": token])
            }
        }
    }
    #endif

    @objc func endActivity(_ call: CAPPluginCall) {
        #if canImport(ActivityKit)
        guard #available(iOS 16.2, *) else {
            call.resolve(["ended": false])
            return
        }
        guard let orderId = call.getInt("orderId") else {
            call.reject("orderId is required", "INVALID_DATA")
            return
        }
        let state = try? decode(OrderActivityContentState.self, from: call.getObject("state"))
        let dismissAfter = call.getInt("dismissAfterSeconds")
        let matching = Activity<OrderActivityAttributes>.activities.filter { $0.attributes.orderId == orderId }
        Task {
            for activity in matching {
                let content = state.map { ActivityContent(state: $0, staleDate: nil) }
                let policy: ActivityUIDismissalPolicy = dismissAfter.map {
                    $0 <= 0 ? .immediate : .after(Date().addingTimeInterval(TimeInterval($0)))
                } ?? .default
                await activity.end(content, dismissalPolicy: policy)
            }
            self.forget(orderId)
            call.resolve(["ended": !matching.isEmpty])
        }
        #else
        call.resolve(["ended": false])
        #endif
    }

    @objc func getPushToken(_ call: CAPPluginCall) {
        guard let orderId = call.getInt("orderId") else {
            call.reject("orderId is required", "INVALID_DATA")
            return
        }
        if let token = token(for: orderId) {
            call.resolve(["token": token])
            return
        }
        #if canImport(ActivityKit)
        if #available(iOS 16.2, *),
           let activity = Activity<OrderActivityAttributes>.activities.first(where: { $0.attributes.orderId == orderId }),
           let data = activity.pushToken {
            let token = hex(data)
            setToken(token, for: orderId)
            call.resolve(["token": token])
            return
        }
        #endif
        call.resolve([:])
    }

    // MARK: - Widget

    @objc func updateWidget(_ call: CAPPluginCall) {
        let active = try? decode(WidgetSnapshot.ActiveOrder.self, from: call.getObject("activeOrder"))
        let last = try? decode(WidgetSnapshot.LastRestaurant.self, from: call.getObject("lastRestaurant"))
        // Keep the previous "last restaurant" when this call doesn't carry one.
        let previous = WidgetStore.load()
        let snapshot = WidgetSnapshot(
            activeOrder: active,
            lastRestaurant: last ?? previous?.lastRestaurant,
            updatedAt: Int(Date().timeIntervalSince1970)
        )
        let saved = WidgetStore.save(snapshot)
        let changed = snapshot.activeOrder != previous?.activeOrder || snapshot.lastRestaurant != previous?.lastRestaurant
        if saved, changed {
            WidgetCenter.shared.reloadTimelines(ofKind: SharedConfig.widgetKind)
        }
        call.resolve(["saved": saved])
    }
}
