// Compiled into BOTH targets (App + CUBEatsWidgetExtension).
//
// The JSON shape of these structs is the backend's
// apps/liveactivities/content.py (attributes / content_state). APNs
// push-to-update decodes `content-state` with a default JSONDecoder, so:
// property names == JSON keys, and times are Int Unix seconds — never
// `Date` (a default decoder reads Date as seconds since 2001, not 1970).

import Foundation
#if canImport(ActivityKit)
import ActivityKit
#endif

/// Status → progress step, shared by the Live Activity and the widget.
enum OrderStep: Int, CaseIterable {
    case placed = 0, confirmed = 1, outForDelivery = 2, delivered = 3

    static let failed = -1

    var shortLabel: String {
        switch self {
        case .placed: return "Placed"
        case .confirmed: return "Confirmed"
        case .outForDelivery: return "On the way"
        case .delivered: return "Delivered"
        }
    }
}

enum OrderStatusText {
    /// The headline for a backend status string.
    static func headline(status: String) -> String {
        switch status {
        case "placed": return "Waiting for the restaurant"
        case "confirmed": return "Being prepared"
        case "out_for_delivery": return "Out for delivery"
        case "delivered": return "Delivered"
        case "refused": return "Declined by the restaurant"
        case "cancelled": return "Cancelled"
        case "expired": return "Timed out"
        default: return "Order update"
        }
    }

    static func isFailed(step: Int) -> Bool { step == OrderStep.failed }
}

func dateFromUnix(_ seconds: Int?) -> Date? {
    guard let seconds else { return nil }
    return Date(timeIntervalSince1970: TimeInterval(seconds))
}

/// The dynamic part. Kept outside the `#if` so it can be unit-checked on
/// macOS (scripts/check_swift_models.sh) where ActivityKit doesn't exist.
struct OrderActivityContentState: Codable, Hashable {
    var status: String
    var step: Int
    var readyAt: Int?
    var etaAt: Int?
    var updatedAt: Int
}

#if canImport(ActivityKit) && os(iOS)
@available(iOS 16.1, *)
struct OrderActivityAttributes: ActivityAttributes {
    typealias ContentState = OrderActivityContentState

    var orderId: Int
    var orderNumber: String
    var restaurantName: String
    var dropOff: String
}
#endif
