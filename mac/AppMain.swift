import Cocoa
import UniformTypeIdentifiers
import WebKit

/// 앱이 꺼지지 않도록 대리자를 여기에 붙잡아 둡니다.
private let appDelegate = AppDelegate()

@main
enum AppMain {
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        app.delegate = appDelegate
        app.run()
    }
}

/// 위쪽 연결 안내와 아래쪽 편집 화면을 한 창에 둡니다.
final class MacRootView: NSView {
    let banner = NSView()
    let titleLabel = NSTextField(labelWithString: "Smart-PIC 맥")
    let statusLabel = NSTextField(labelWithString: "서버를 켜는 중입니다.")
    let urlLabel = NSTextField(labelWithString: "이 맥에서만 쓰는 고사양 편집기입니다.")
    let codeLabel = NSTextField(labelWithString: "2.5D, 빈틈 메우기, AI 생성, 최종 영상은 이 앱에서만 만듭니다.")
    let noteLabel = NSTextField(wrappingLabelWithString: "폰 앱과 패드 앱은 각자 기기에서 할 수 있는 일만 합니다. 맥 연결은 필요하지 않습니다.")
    let webView: WKWebView

    init(webView: WKWebView) {
        self.webView = webView
        super.init(frame: .zero)
        wantsLayer = true
        layer?.backgroundColor = NSColor(srgbRed: 20 / 255, green: 17 / 255, blue: 14 / 255, alpha: 1).cgColor

        banner.wantsLayer = true
        banner.layer?.backgroundColor = NSColor(srgbRed: 34 / 255, green: 28 / 255, blue: 23 / 255, alpha: 1).cgColor

        titleLabel.font = NSFont.boldSystemFont(ofSize: 20)
        titleLabel.textColor = NSColor(srgbRed: 244 / 255, green: 236 / 255, blue: 227 / 255, alpha: 1)
        for label in [statusLabel, urlLabel, codeLabel, noteLabel] {
            label.textColor = NSColor(srgbRed: 203 / 255, green: 187 / 255, blue: 169 / 255, alpha: 1)
            label.font = NSFont.systemFont(ofSize: 14)
        }
        urlLabel.font = NSFont.systemFont(ofSize: 15, weight: .semibold)
        urlLabel.textColor = NSColor(srgbRed: 143 / 255, green: 191 / 255, blue: 122 / 255, alpha: 1)
        codeLabel.font = NSFont.systemFont(ofSize: 14)
        codeLabel.textColor = NSColor(srgbRed: 224 / 255, green: 161 / 255, blue: 90 / 255, alpha: 1)
        noteLabel.textColor = NSColor(srgbRed: 224 / 255, green: 161 / 255, blue: 90 / 255, alpha: 1)

        [titleLabel, statusLabel, urlLabel, codeLabel, noteLabel].forEach { banner.addSubview($0) }
        addSubview(banner)
        addSubview(webView)
    }

    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        let bannerHeight: CGFloat = 148
        banner.frame = NSRect(x: 0, y: bounds.height - bannerHeight, width: bounds.width, height: bannerHeight)
        webView.frame = NSRect(x: 0, y: 0, width: bounds.width, height: max(0, bounds.height - bannerHeight))
        titleLabel.frame = NSRect(x: 20, y: 112, width: bounds.width - 40, height: 26)
        statusLabel.frame = NSRect(x: 20, y: 88, width: bounds.width - 40, height: 20)
        urlLabel.frame = NSRect(x: 20, y: 60, width: bounds.width - 40, height: 24)
        codeLabel.frame = NSRect(x: 20, y: 32, width: bounds.width - 40, height: 26)
        noteLabel.frame = NSRect(x: 20, y: 8, width: bounds.width - 40, height: 22)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    private var window: NSWindow?
    private var rootView: MacRootView?
    private var webView: WKWebView?
    private var serverProcess: Process?
    private var startedServer = false
    private var refreshTimer: Timer?
    private let port = 8765

    func applicationDidFinishLaunching(_ notification: Notification) {
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Smart-PIC 맥"
        window.minSize = NSSize(width: 900, height: 640)
        window.backgroundColor = NSColor(srgbRed: 20 / 255, green: 17 / 255, blue: 14 / 255, alpha: 1)
        window.center()

        let web = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        web.navigationDelegate = self
        web.uiDelegate = self
        let root = MacRootView(webView: web)
        window.contentView = root
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        self.window = window
        self.webView = web
        self.rootView = root

        DispatchQueue.global(qos: .userInitiated).async {
            self.startEverything()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    /// 맥 파일 고르기 창에서 mp3 같은 음악과 사진을 고를 수 있게 합니다.
    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.allowedContentTypes = allowedTypes(for: parameters)
        panel.begin { result in
            if result == .OK {
                completionHandler(panel.urls)
            } else {
                completionHandler(nil)
            }
        }
    }

    private func allowedTypes(for parameters: WKOpenPanelParameters) -> [UTType] {
        let mimes = (parameters.value(forKey: "_acceptedMIMETypes") as? [String])
            ?? (parameters.value(forKey: "acceptedMIMETypes") as? [String])
            ?? []
        let extensions = (parameters.value(forKey: "_acceptedFileExtensions") as? [String])
            ?? (parameters.value(forKey: "acceptedFileExtensions") as? [String])
            ?? []
        var types: [UTType] = []

        for ext in extensions {
            let clean = ext.trimmingCharacters(in: CharacterSet(charactersIn: ".")).lowercased()
            if let type = UTType(filenameExtension: clean), !types.contains(type) {
                types.append(type)
            }
        }

        for mime in mimes {
            let lower = mime.lowercased()
            if lower == "audio/*" || lower.hasPrefix("audio/") {
                if !types.contains(.audio) { types.append(.audio) }
                if !types.contains(.mp3) { types.append(.mp3) }
                continue
            }
            if lower == "image/*" || lower.hasPrefix("image/") {
                if !types.contains(.image) { types.append(.image) }
                continue
            }
            if let type = UTType(mimeType: mime), !type.identifier.hasPrefix("dyn."), !types.contains(type) {
                types.append(type)
            }
        }

        if types.isEmpty {
            types = [.item]
        }
        return types
    }

    func applicationWillTerminate(_ notification: Notification) {
        refreshTimer?.invalidate()
        if startedServer {
            serverProcess?.terminate()
        }
    }

    private func projectRoot() -> URL? {
        var url = Bundle.main.bundleURL
        for _ in 0..<6 {
            url.deleteLastPathComponent()
            let marker = url.appendingPathComponent("server/main.py")
            if FileManager.default.fileExists(atPath: marker.path) {
                return url
            }
        }
        let fallback = URL(fileURLWithPath: "/Users/anyplan/Dev/Smart-PIC", isDirectory: true)
        if FileManager.default.fileExists(atPath: fallback.appendingPathComponent("server/main.py").path) {
            return fallback
        }
        return nil
    }

    private func startEverything() {
        guard let root = projectRoot() else {
            showStatus("Smart-PIC 폴더를 찾지 못했습니다. 앱을 Smart-PIC 폴더 안에 두세요.")
            return
        }
        let python = root.appendingPathComponent(".venv/bin/python")
        if !FileManager.default.isExecutableFile(atPath: python.path) {
            showStatus("맥 준비가 아직입니다. Python 가상환경이 없습니다.")
            return
        }

        ensureUiBuilt(root: root)

        if !serverIsHealthy() {
            do {
                try startServer(root: root, python: python)
                startedServer = true
            } catch {
                showStatus("서버를 켜지 못했습니다.")
                return
            }
        }

        let ready = waitForHealth(seconds: 40)
        DispatchQueue.main.async {
            if ready {
                self.rootView?.statusLabel.stringValue = "서버와 편집 화면이 켜졌습니다. 이 창을 닫으면 서버도 함께 꺼집니다."
                self.webView?.load(URLRequest(url: URL(string: "http://127.0.0.1:\(self.port)/")!))
                self.refreshTimer = nil
            } else {
                self.rootView?.statusLabel.stringValue = "서버가 응답하지 않습니다. 잠시 뒤 앱을 다시 열어 주세요."
            }
        }
    }

    private func ensureUiBuilt(root: URL) {
        let dist = root.appendingPathComponent("app/dist/index.html")
        if FileManager.default.fileExists(atPath: dist.path) {
            return
        }
        showStatus("편집 화면을 처음 준비하는 중입니다.")
        let npm = ["/opt/homebrew/bin/npm", "/usr/local/bin/npm"].first { FileManager.default.isExecutableFile(atPath: $0) }
        guard let npm else { return }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: npm)
        process.arguments = ["run", "build"]
        process.currentDirectoryURL = root.appendingPathComponent("app")
        process.environment = guiEnvironment()
        try? process.run()
        process.waitUntilExit()
    }

    private func startServer(root: URL, python: URL) throws {
        let process = Process()
        process.executableURL = python
        process.arguments = ["-m", "server.main"]
        process.currentDirectoryURL = root
        var env = guiEnvironment()
        env["SMARTPIC_HOST"] = "127.0.0.1"
        env["SMARTPIC_PORT"] = String(port)
        env["SMARTPIC_PERSONAL"] = "1"
        process.environment = env
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        try process.run()
        serverProcess = process
    }

    private func guiEnvironment() -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        let extra = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        env["PATH"] = extra + ":" + (env["PATH"] ?? "")
        return env
    }

    private func serverIsHealthy() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:\(port)/health") else { return false }
        let semaphore = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: url) { data, response, _ in
            if let http = response as? HTTPURLResponse, http.statusCode == 200, data != nil {
                ok = true
            }
            semaphore.signal()
        }.resume()
        _ = semaphore.wait(timeout: .now() + 2)
        return ok
    }

    private func waitForHealth(seconds: Int) -> Bool {
        for _ in 0..<(seconds * 2) {
            if serverIsHealthy() { return true }
            Thread.sleep(forTimeInterval: 0.5)
        }
        return false
    }

    private func showStatus(_ text: String) {
        DispatchQueue.main.async {
            self.rootView?.statusLabel.stringValue = text
        }
    }
}
