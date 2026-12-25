// macOS-only stand-in for the iOS-only Live Activity widget so the widget
// extension's other sources can be type-checked against the macOS SDK.
import SwiftUI
import WidgetKit

struct OrderLiveActivity: Widget {
    var body: some WidgetConfiguration { EmptyWidgetConfiguration() }
}
