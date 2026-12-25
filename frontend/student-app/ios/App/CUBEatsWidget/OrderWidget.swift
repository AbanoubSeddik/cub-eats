// Home Screen widget (small + medium): the active order's status and ETA,
// or "Order again from <last restaurant>". Reads only the App Group
// snapshot the app writes (WidgetStore) — no network, no auth token.

import SwiftUI
import WidgetKit

struct OrderEntry: TimelineEntry {
    let date: Date
    let snapshot: WidgetSnapshot?
}

struct OrderTimelineProvider: TimelineProvider {
    func placeholder(in context: Context) -> OrderEntry {
        OrderEntry(date: Date(), snapshot: .preview)
    }

    func getSnapshot(in context: Context, completion: @escaping (OrderEntry) -> Void) {
        completion(OrderEntry(date: Date(), snapshot: context.isPreview ? .preview : WidgetStore.load()))
    }

    func getTimeline(in context: Context, completion: @escaping (Timeline<OrderEntry>) -> Void) {
        let now = Date()
        let snapshot = WidgetStore.load()
        var entries = [OrderEntry(date: now, snapshot: snapshot)]
        // Re-render when the active order would age out, so a stale
        // "Out for delivery" doesn't sit there forever if the app is
        // never reopened.
        if let snapshot, snapshot.currentOrder(now: now) != nil {
            let expiry = Date(timeIntervalSince1970: TimeInterval(snapshot.updatedAt) + SharedConfig.activeOrderMaxAge)
            entries.append(OrderEntry(date: expiry, snapshot: snapshot))
        }
        completion(Timeline(entries: entries, policy: .never))
    }
}

struct OrderWidget: Widget {
    var body: some WidgetConfiguration {
        StaticConfiguration(kind: SharedConfig.widgetKind, provider: OrderTimelineProvider()) { entry in
            OrderWidgetView(entry: entry)
        }
        .configurationDisplayName("CUB Eats")
        .description("Your current order, or a quick way to order again.")
        .supportedFamilies([.systemSmall, .systemMedium])
    }
}

struct OrderWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: OrderEntry

    var body: some View {
        content
            .padding(family == .systemSmall ? 2 : 4)
            .widgetBackground(Palette.navy)
    }

    @ViewBuilder
    private var content: some View {
        if let order = entry.snapshot?.currentOrder(now: entry.date) {
            ActiveOrderView(order: order, family: family)
                .widgetURL(DeepLink.order(order.orderId))
        } else if let last = entry.snapshot?.lastRestaurant {
            OrderAgainView(restaurant: last, family: family)
                .widgetURL(DeepLink.restaurant(last.restaurantId))
        } else {
            EmptyStateView()
                .widgetURL(DeepLink.url(path: "/restaurants"))
        }
    }
}

private struct ActiveOrderView: View {
    let order: WidgetSnapshot.ActiveOrder
    let family: WidgetFamily

    var body: some View {
        VStack(alignment: .leading, spacing: family == .systemSmall ? 6 : 8) {
            HStack {
                Text(order.restaurantName).font(.caption).bold().lineLimit(1)
                if family != .systemSmall {
                    Spacer()
                    Text("#\(order.orderNumber)").font(.caption).monospacedDigit().opacity(0.7)
                }
            }
            Text(OrderStatusText.headline(status: order.status))
                .font(family == .systemSmall ? .subheadline : .headline).bold()
                .foregroundStyle(Palette.status(step: order.step))
                .lineLimit(2)
                .minimumScaleFactor(0.8)
            Spacer(minLength: 0)
            RouteFill(step: order.step, compact: family == .systemSmall)
            if let line = EtaText.line(status: order.status, readyAt: order.readyAt, etaAt: order.etaAt) {
                Text(line).font(.caption2).monospacedDigit().lineLimit(1)
            }
            if family != .systemSmall {
                Label(order.dropOff, systemImage: "mappin.and.ellipse").font(.caption2).lineLimit(1).opacity(0.8)
            }
        }
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

private struct OrderAgainView: View {
    let restaurant: WidgetSnapshot.LastRestaurant
    let family: WidgetFamily

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("CUB Eats").font(.caption2).bold().textCase(.uppercase).opacity(0.7)
            Spacer(minLength: 0)
            Text("Order again from").font(.caption).opacity(0.85)
            Text(restaurant.name)
                .font(family == .systemSmall ? .headline : .title3).bold()
                .lineLimit(2).minimumScaleFactor(0.7)
            HStack(spacing: 4) {
                Text("Open menu").font(.caption).bold()
                Image(systemName: "arrow.right").font(.caption)
            }
            .padding(.horizontal, 10).padding(.vertical, 5)
            .background(Capsule().fill(Palette.mobilityBlue))
        }
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomLeading)
    }
}

private struct EmptyStateView: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("CUB Eats").font(.headline).bold()
            Spacer(minLength: 0)
            Text("Hungry? Campus food in a short walk.").font(.caption).opacity(0.85)
        }
        .foregroundStyle(.white)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

extension View {
    /// iOS 17 requires containerBackground for widgets; iOS 16 uses a
    /// plain background.
    @ViewBuilder
    func widgetBackground(_ color: Color) -> some View {
        if #available(iOS 17.0, *) {
            containerBackground(color, for: .widget)
        } else {
            background(color)
        }
    }
}

extension WidgetSnapshot {
    static let preview = WidgetSnapshot(
        activeOrder: .init(
            orderId: 1, orderNumber: "A1B2C3", restaurantName: "Wok This Way", dropOff: "Krupp — Block A",
            status: "out_for_delivery", step: 2, readyAt: nil,
            etaAt: Int(Date().addingTimeInterval(8 * 60).timeIntervalSince1970)
        ),
        lastRestaurant: .init(restaurantId: 1, name: "Wok This Way"),
        updatedAt: Int(Date().timeIntervalSince1970)
    )
}
