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
        if let dir = LiveUpdateLauncher.prepareLaunch() {
            descriptor.appLocation = dir
        }
        return descriptor
    }

    override open func capacitorDidLoad() {
        bridge?.registerPluginInstance(LiveUpdatePlugin())
    }
}
