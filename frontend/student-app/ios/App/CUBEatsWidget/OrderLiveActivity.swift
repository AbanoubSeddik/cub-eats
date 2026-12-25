// Lock Screen + Dynamic Island UI for an active order. Data:
// OrderActivityAttributes (static) + OrderActivityContentState (dynamic),
// started/updated locally by LiveActivityPlugin and remotely by the
// backend's APNs sender (apps/liveactivities).

import ActivityKit
import SwiftUI
import WidgetKit

struct OrderLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: OrderActivityAttributes.self) { context in
            LockScreenView(attributes: context.attributes, state: context.state, isStale: context.isStale)
                .activityBackgroundTint(Palette.navy)
                .activitySystemActionForegroundColor(.white)
                .widgetURL(DeepLink.order(context.attributes.orderId))
        } dynamicIsland: { context in
            let state = context.state
            let attributes = context.attributes
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(attributes.restaurantName).font(.caption).bold().lineLimit(1)
                        Text("#\(attributes.orderNumber)").font(.caption2).foregroundStyle(.secondary).monospacedDigit()
                    }
                }
                DynamicIslandExpandedRegion(.trailing) {
                    CountdownOrTime(state: state).font(.caption).bold()
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(OrderStatusText.headline(status: state.status))
                            .font(.subheadline).bold()
                            .foregroundStyle(Palette.status(step: state.step))
                        RouteFill(step: state.step)
                        Label(attributes.dropOff, systemImage: "mappin.and.ellipse").font(.caption2).lineLimit(1)
                    }
                }
            } compactLeading: {
                Image(systemName: icon(for: state))
                    .foregroundStyle(Palette.status(step: state.step))
            } compactTrailing: {
                CountdownOrTime(state: state).font(.caption2).frame(maxWidth: 56)
            } minimal: {
                Image(systemName: icon(for: state))
                    .foregroundStyle(Palette.status(step: state.step))
            }
            .widgetURL(DeepLink.order(attributes.orderId))
            .keylineTint(Palette.mobilityBlue)
        }
    }

    private func icon(for state: OrderActivityContentState) -> String {
        switch state.status {
        case "out_for_delivery": return "figure.walk"
        case "delivered": return "checkmark.circle.fill"
        case "confirmed": return "frying.pan"
        case "placed": return "clock"
        default: return "xmark.circle"
        }
    }
}

/// While an arrival estimate in the future exists: a live countdown the
/// system ticks without any update ("12:04"); otherwise a short label.
struct CountdownOrTime: View {
    let state: OrderActivityContentState

    var body: some View {
        if let eta = dateFromUnix(state.etaAt), eta > Date(), state.step >= 0, state.step < OrderStep.delivered.rawValue {
            Text(timerInterval: Date()...eta, countsDown: true)
                .monospacedDigit()
                .multilineTextAlignment(.trailing)
        } else if let step = OrderStep(rawValue: state.step) {
            Text(step.shortLabel)
        } else {
            Text("Ended")
        }
    }
}

struct LockScreenView: View {
    let attributes: OrderActivityAttributes
    let state: OrderActivityContentState
    let isStale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline) {
                Text(attributes.restaurantName).font(.headline).lineLimit(1)
                Spacer()
                Text("#\(attributes.orderNumber)").font(.subheadline).monospacedDigit().opacity(0.8)
            }
            Text(OrderStatusText.headline(status: state.status))
                .font(.title3).bold()
                .foregroundStyle(Palette.status(step: state.step))
            RouteFill(step: state.step)
            HStack {
                Label(attributes.dropOff, systemImage: "mappin.and.ellipse").lineLimit(1)
                Spacer()
                if let line = EtaText.line(status: state.status, readyAt: state.readyAt, etaAt: state.etaAt) {
                    Text(line).monospacedDigit()
                }
            }
            .font(.caption)
            if isStale {
                Text("Open CUB Eats for the latest status").font(.caption2).opacity(0.7)
            }
        }
        .foregroundStyle(.white)
        .padding(16)
    }
}
