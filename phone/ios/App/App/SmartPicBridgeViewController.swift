import Capacitor

/// 사진 앱 저장 기능을 앱에 붙입니다.
class SmartPicBridgeViewController: CAPBridgeViewController {
    override open func capacitorDidLoad() {
        bridge?.registerPluginInstance(PhotosSavePlugin())
    }
}
