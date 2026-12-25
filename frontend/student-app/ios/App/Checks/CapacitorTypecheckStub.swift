// TYPECHECK-ONLY stand-in for the parts of Capacitor's API that
// LiveActivityPlugin / CUBBridgeViewController / SceneDelegate use, so they
// can be type-checked against the iOS SDK with plain swiftc (no Xcode
// build, no SPM fetch). Signatures mirror Capacitor 8 (capacitor-swift-pm).
// Never compiled into the app. Used by run_checks.sh.
import UIKit
import WebKit

public protocol JSValue {}
extension String: JSValue {}
extension NSNumber: JSValue {}
extension NSNull: JSValue {}
extension Int: JSValue {}
extension Bool: JSValue {}
extension Double: JSValue {}
extension Dictionary: JSValue where Key == String, Value == JSValue {}
extension Array: JSValue where Element == JSValue {}
public typealias JSObject = [String: JSValue]

public let CAPPluginReturnPromise = "promise"

public class CAPPluginMethod: NSObject {
    public init(name: String, returnType: String) {}
}

open class CAPPluginCall: NSObject {
    public func getObject(_ key: String) -> JSObject? { nil }
    public func getInt(_ key: String) -> Int? { nil }
    public func resolve(_ data: [String: Any] = [:]) {}
    public func reject(_ message: String, _ code: String? = nil, _ error: Error? = nil, _ data: [String: Any]? = nil) {}
}

public protocol CAPBridgedPlugin {
    var identifier: String { get }
    var jsName: String { get }
    var pluginMethods: [CAPPluginMethod] { get }
}

open class CAPPlugin: NSObject {
    public func notifyListeners(_ eventName: String, data: [String: Any]?) {}
}

public protocol CAPBridgeProtocol: AnyObject {
    func registerPluginInstance(_ pluginInstance: CAPPlugin)
}

open class CAPBridgeViewController: UIViewController {
    public var bridge: CAPBridgeProtocol? { nil }
    public var webView: WKWebView? { nil }
    open func capacitorDidLoad() {}
}

public final class SceneDelegateProxy {
    public static let shared = SceneDelegateProxy()
    public func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {}
    public func scene(_ scene: UIScene, openURLContexts: Set<UIOpenURLContext>) {}
    public func scene(_ scene: UIScene, continue userActivity: NSUserActivity) {}
}
