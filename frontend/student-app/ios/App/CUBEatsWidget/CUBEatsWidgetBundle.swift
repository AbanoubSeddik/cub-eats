// Widget extension entry point: the Home Screen widget + the Live
// Activity UI (ActivityKit UI must live in a widget extension).

import SwiftUI
import WidgetKit

@main
struct CUBEatsWidgetBundle: WidgetBundle {
    var body: some Widget {
        OrderWidget()
        OrderLiveActivity()
    }
}

/// "The Short Walk" tokens (CLAUDE.md design system).
enum Palette {
    static let navy = Color(red: 0x00 / 255, green: 0x20 / 255, blue: 0x4D / 255)
    static let mobilityBlue = Color(red: 0x00 / 255, green: 0xB2 / 255, blue: 0xFF / 255)
    static let healthyGreen = Color(red: 0x00 / 255, green: 0xD1 / 255, blue: 0x9E / 255)
    static let diversityRed = Color(red: 0xEB / 255, green: 0x17 / 255, blue: 0x00 / 255)
    static let shinyYellow = Color(red: 0xFF / 255, green: 0xC7 / 255, blue: 0x00 / 255)
    static let lightGrey = Color(red: 0xF9 / 255, green: 0xF9 / 255, blue: 0xF9 / 255)

    /// Semantic status colour: yellow = pending, green = confirmed / on the
    /// way / delivered, red = refused / cancelled / expired.
    static func status(step: Int) -> Color {
        if step == OrderStep.failed { return diversityRed }
        if step == OrderStep.placed.rawValue { return shinyYellow }
        return healthyGreen
    }
}

/// The route-fill motif: four waypoints joined by segments that fill as
/// the order moves (placed → confirmed → on the way → delivered).
struct RouteFill: View {
    let step: Int
    var compact = false

    var body: some View {
        let failed = step == OrderStep.failed
        HStack(spacing: 0) {
            ForEach(OrderStep.allCases, id: \.rawValue) { waypoint in
                let reached = !failed && step >= waypoint.rawValue
                Circle()
                    .fill(reached ? Palette.status(step: step) : Color.gray.opacity(0.35))
                    .frame(width: compact ? 6 : 9, height: compact ? 6 : 9)
                if waypoint != .delivered {
                    Capsule()
                        .fill(!failed && step > waypoint.rawValue ? Palette.status(step: step) : Color.gray.opacity(0.25))
                        .frame(height: compact ? 2 : 3)
                }
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(failed ? "Order ended" : "Step \(max(step, 0) + 1) of 4")
    }
}

/// "Arriving ~19:55" / "Ready around 19:40" / headline fallback.
enum EtaText {
    static func line(status: String, readyAt: Int?, etaAt: Int?) -> String? {
        let formatter = DateFormatter()
        formatter.timeStyle = .short
        formatter.dateStyle = .none
        if status == "delivered", let delivered = dateFromUnix(etaAt) {
            return "Delivered at \(formatter.string(from: delivered))"
        }
        if let eta = dateFromUnix(etaAt) {
            return "Arriving ~\(formatter.string(from: eta))"
        }
        if let ready = dateFromUnix(readyAt) {
            return "Ready around \(formatter.string(from: ready))"
        }
        return nil
    }
}
