import Capacitor
import UIKit

/// The app's Capacitor view controller (SceneDelegate creates it). Two jobs:
/// pick which web bundle this launch serves (live updates — built-in, the
/// last good download, or a new one on trial), and register the app-local
/// LiveUpdate plugin (Capacitor 8 way for local plugins:
/// registerPluginInstance in capacitorDidLoad).
class MainViewController: CAPBridgeViewController {
    override open func instanceDescriptor() -> InstanceDescriptor {
        let descriptor = super.instanceDescriptor()
        // The launcher is authoritative: also for the built-in bundle, so a
        // base path persisted through Capacitor's own WebView plugin can't
        // override the live-update decision.
        if let dir = LiveUpdateLauncher.prepareLaunch() ?? LiveUpdateEnvironment.builtinWebDir {
            descriptor.appLocation = dir
        }
        return descriptor
    }

    override open func capacitorDidLoad() {
        bridge?.registerPluginInstance(LiveUpdatePlugin())
    }
}
