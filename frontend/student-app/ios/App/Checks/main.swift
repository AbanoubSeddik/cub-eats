// macOS-runnable checks for the code shared by the app and the widget
// extension (no iOS SDK on the build machine). Run: ./run_checks.sh
import Foundation

var failures = 0
func check(_ condition: Bool, _ message: String) {
    if condition { print("ok   - \(message)") } else { failures += 1; print("FAIL - \(message)") }
}

// 1. content-state exactly as apps/liveactivities/content.py emits it (and
//    as APNs delivers it inside aps.content-state).
let apnsBody = """
{"aps":{"timestamp":1766600400,"event":"update","content-state":{"status":"confirmed","step":1,"readyAt":1766602800,"etaAt":1766603460,"updatedAt":1766600400},"stale-date":1766605260}}
"""
struct Aps: Decodable { let aps: Inner
    struct Inner: Decodable { let event: String; let contentState: OrderActivityContentState
        enum CodingKeys: String, CodingKey { case event; case contentState = "content-state" } } }
do {
    let decoded = try JSONDecoder().decode(Aps.self, from: Data(apnsBody.utf8))
    let state = decoded.aps.contentState
    check(state.status == "confirmed" && state.step == 1, "decodes status/step with a default JSONDecoder")
    check(state.readyAt == 1766602800 && state.etaAt == 1766603460, "decodes Unix-second Ints")
    check(dateFromUnix(state.etaAt) == Date(timeIntervalSince1970: 1766603460), "Unix seconds map to the right Date (1970 epoch)")
} catch { check(false, "decode APNs body: \(error)") }

// 2. nulls and missing optionals (placed order).
let placed = #"{"status":"placed","step":0,"readyAt":null,"etaAt":null,"updatedAt":1}"#
let placedMissing = #"{"status":"placed","step":0,"updatedAt":1}"#
check((try? JSONDecoder().decode(OrderActivityContentState.self, from: Data(placed.utf8)))?.etaAt == nil, "null optionals decode as nil")
check((try? JSONDecoder().decode(OrderActivityContentState.self, from: Data(placedMissing.utf8))) != nil, "absent optionals decode")

// 3. The plugin path: JSONSerialization of a bridged JS object (numbers
//    arrive as NSNumber doubles) must still decode into Int fields.
let jsObject: [String: Any] = ["status": "out_for_delivery", "step": NSNumber(value: 2.0), "readyAt": NSNull(), "etaAt": NSNumber(value: 1766603460.0), "updatedAt": NSNumber(value: 1766600400.0)]
do {
    let data = try JSONSerialization.data(withJSONObject: jsObject)
    let state = try JSONDecoder().decode(OrderActivityContentState.self, from: data)
    check(state.step == 2 && state.etaAt == 1766603460 && state.readyAt == nil, "JS-bridged doubles decode into Int fields")
} catch { check(false, "JS bridge decode: \(error)") }

// 4. Widget snapshot written by updateWidget (shape from src/lib/liveActivity.ts).
let active: [String: Any] = ["orderId": NSNumber(value: 12.0), "orderNumber": "A1B2C3", "restaurantName": "Wok This Way", "dropOff": "Krupp — Block A", "status": "out_for_delivery", "step": NSNumber(value: 2.0), "readyAt": NSNull(), "etaAt": NSNumber(value: 1766603460.0)]
do {
    let order = try JSONDecoder().decode(WidgetSnapshot.ActiveOrder.self, from: JSONSerialization.data(withJSONObject: active))
    let now = Date(timeIntervalSince1970: 1766600400)
    let fresh = WidgetSnapshot(activeOrder: order, lastRestaurant: .init(restaurantId: 3, name: "Wok This Way"), updatedAt: 1766600000)
    check(fresh.currentOrder(now: now)?.orderId == 12, "fresh active order is shown")
    let stale = WidgetSnapshot(activeOrder: order, lastRestaurant: nil, updatedAt: 1766600400 - 4 * 3600)
    check(stale.currentOrder(now: now) == nil, "active order older than 3 h is dropped")
    var delivered = order; delivered.step = 3; delivered.status = "delivered"
    check(WidgetSnapshot(activeOrder: delivered, lastRestaurant: nil, updatedAt: 1766600400).currentOrder(now: now) == nil, "delivered order falls back to order-again")
    let suite = "cubeats.checks.\(UUID().uuidString)"
    let defaults = UserDefaults(suiteName: suite)!
    check(WidgetStore.save(fresh, defaults: defaults) && WidgetStore.load(defaults: defaults) == fresh, "App Group store round-trips")
    defaults.removePersistentDomain(forName: suite)
} catch { check(false, "widget snapshot: \(error)") }

// 5. Deep-link allowlist.
check(DeepLink.order(12)?.absoluteString == "cubeats://open?path=/orders/12", "order deep link format")
check(DeepLink.path(from: DeepLink.restaurant(7)!) == "/restaurants/7", "restaurant link round-trips")
for bad in ["cubeats://open?path=/orders/12/../../evil", "cubeats://open?path=javascript:alert(1)", "https://open?path=/orders/1",
            "cubeats://other?path=/orders/1", "cubeats://open?path=/orders/1%27);alert(1)//", "cubeats://open", "cubeats://open?path=//evil.com"] {
    check(DeepLink.path(from: URL(string: bad)!) == nil, "rejects \(bad)")
}

// 6. Status helpers.
check(OrderStatusText.headline(status: "out_for_delivery") == "Out for delivery", "headline text")
check(OrderStep.allCases.count == 4 && OrderStep.failed == -1, "4 waypoints + failed")

print(failures == 0 ? "\nALL CHECKS PASSED" : "\n\(failures) CHECK(S) FAILED")
exit(failures == 0 ? 0 : 1)
