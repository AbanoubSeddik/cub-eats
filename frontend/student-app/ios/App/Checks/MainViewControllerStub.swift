// Type-check stand-in for App/MainViewController.swift (live updates), which
// needs more of Capacitor than CapacitorTypecheckStub.swift provides. The
// real class is compiled by the xcodebuild check in CI/locally.
import Capacitor

class MainViewController: CAPBridgeViewController {}
