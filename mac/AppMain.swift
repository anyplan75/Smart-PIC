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
    let folderButton = NSButton(title: "Smart-PIC 폴더 고르기", target: nil, action: nil)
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

        folderButton.bezelStyle = .rounded
        folderButton.isHidden = true

        [titleLabel, statusLabel, urlLabel, codeLabel, noteLabel, folderButton].forEach { banner.addSubview($0) }
        addSubview(banner)
        addSubview(webView)
    }

    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        let bannerHeight: CGFloat = 148
        banner.frame = NSRect(x: 0, y: bounds.height - bannerHeight, width: bounds.width, height: bannerHeight)
        webView.frame = NSRect(x: 0, y: 0, width: bounds.width, height: max(0, bounds.height - bannerHeight))
        titleLabel.frame = NSRect(x: 20, y: 112, width: bounds.width - 220, height: 26)
        folderButton.frame = NSRect(x: max(20, bounds.width - 190), y: 110, width: 170, height: 28)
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
    private var scopedRoot: URL?
    private let port = 8765
    private let bookmarkKey = "smartpic.projectRootBookmark"
    private let darkBackground = NSColor(srgbRed: 20 / 255, green: 17 / 255, blue: 14 / 255, alpha: 1)

    func applicationDidFinishLaunching(_ notification: Notification) {
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Smart-PIC 맥"
        window.minSize = NSSize(width: 900, height: 640)
        window.backgroundColor = darkBackground
        window.center()

        let web = WKWebView(frame: .zero, configuration: WKWebViewConfiguration())
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        if #available(macOS 12.0, *) {
            web.underPageBackgroundColor = darkBackground
        }
        let root = MacRootView(webView: web)
        root.folderButton.target = self
        root.folderButton.action = #selector(chooseProjectFolder)
        window.contentView = root
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        self.window = window
        self.webView = web
        self.rootView = root

        DispatchQueue.global(qos: .userInitiated).async {
            self.startEverything(allowPrompt: true)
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

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        showStatus("서버와 편집 화면이 켜졌습니다. 이 창을 닫으면 서버도 함께 꺼집니다.")
        showFolderButton(false)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        showStatus("편집 화면을 열지 못했습니다. 앱을 다시 열어 주세요.")
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        showStatus("편집 화면을 열지 못했습니다. 서버가 켜져 있는지 확인해 주세요.")
    }

    @objc private func chooseProjectFolder() {
        DispatchQueue.global(qos: .userInitiated).async {
            self.startEverything(allowPrompt: true, forcePrompt: true)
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
        scopedRoot?.stopAccessingSecurityScopedResource()
    }

    /// 폴더 안의 서버 파일과 파이썬을 실제로 읽을 수 있는지 확인합니다.
    private func canUseProject(_ root: URL) -> Bool {
        let marker = root.appendingPathComponent("server/main.py")
        let python = root.appendingPathComponent(".venv/bin/python")
        guard let data = try? Data(contentsOf: marker), !data.isEmpty else {
            return false
        }
        return FileManager.default.isReadableFile(atPath: python.path)
    }

    private func knownProjectRoots() -> [URL] {
        var roots: [URL] = []
        var url = Bundle.main.bundleURL
        for _ in 0..<6 {
            url.deleteLastPathComponent()
            roots.append(url)
        }
        roots.append(URL(fileURLWithPath: "/Users/anyplan/Dev/Smart-PIC", isDirectory: true))
        return roots
    }

    private func loadBookmarkedRoot() -> URL? {
        guard let data = UserDefaults.standard.data(forKey: bookmarkKey) else {
            return nil
        }
        var stale = false
        guard let url = try? URL(
            resolvingBookmarkData: data,
            options: [.withSecurityScope],
            relativeTo: nil,
            bookmarkDataIsStale: &stale
        ) else {
            return nil
        }
        _ = url.startAccessingSecurityScopedResource()
        scopedRoot = url
        if stale {
            saveBookmark(for: url)
        }
        return canUseProject(url) ? url : nil
    }

    private func saveBookmark(for url: URL) {
        guard let data = try? url.bookmarkData(
            options: [.withSecurityScope],
            includingResourceValuesForKeys: nil,
            relativeTo: nil
        ) else {
            return
        }
        UserDefaults.standard.set(data, forKey: bookmarkKey)
    }

    private func projectRoot(allowPrompt: Bool, forcePrompt: Bool) -> URL? {
        if !forcePrompt {
            if let bookmarked = loadBookmarkedRoot() {
                return bookmarked
            }
            for candidate in knownProjectRoots() {
                if canUseProject(candidate) {
                    return candidate
                }
            }
        }
        guard allowPrompt, let chosen = askForProjectRoot() else {
            return nil
        }
        _ = chosen.startAccessingSecurityScopedResource()
        scopedRoot = chosen
        guard canUseProject(chosen) else {
            return nil
        }
        saveBookmark(for: chosen)
        return chosen
    }

    private func askForProjectRoot() -> URL? {
        let semaphore = DispatchSemaphore(value: 0)
        var chosen: URL?
        DispatchQueue.main.async {
            self.showFolderButton(true)
            self.showStatus("Smart-PIC 폴더를 골라 주세요. 서버와 편집 화면이 그 폴더에서 켜집니다.")
            let panel = NSOpenPanel()
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.allowsMultipleSelection = false
            panel.canCreateDirectories = false
            panel.message = "Smart-PIC 폴더를 고르세요. 보통 /Users/anyplan/Dev/Smart-PIC 입니다."
            panel.prompt = "이 폴더 사용"
            panel.directoryURL = URL(fileURLWithPath: "/Users/anyplan/Dev/Smart-PIC", isDirectory: true)
            panel.begin { result in
                if result == .OK {
                    chosen = panel.url
                }
                semaphore.signal()
            }
        }
        semaphore.wait()
        return chosen
    }

    private func startEverything(allowPrompt: Bool, forcePrompt: Bool = false) {
        guard let root = projectRoot(allowPrompt: allowPrompt, forcePrompt: forcePrompt) else {
            showStatus("Smart-PIC 폴더를 열 수 없습니다. 위쪽 단추로 폴더를 다시 골라 주세요.")
            showFolderButton(true)
            return
        }
        let python = root.appendingPathComponent(".venv/bin/python")
        if !FileManager.default.isReadableFile(atPath: python.path) {
            showStatus("맥 준비가 아직입니다. Python 가상환경이 없습니다.")
            showFolderButton(true)
            return
        }

        ensureUiBuilt(root: root)

        if !serverIsHealthy() {
            do {
                try startServer(root: root, python: python)
                startedServer = true
            } catch {
                showStatus("서버를 켜지 못했습니다. Smart-PIC 폴더를 다시 골라 주세요.")
                showFolderButton(true)
                return
            }
        }

        let ready = waitForHealth(seconds: 40)
        let pageReady = ready && editorPageIsReady()
        DispatchQueue.main.async {
            if pageReady {
                self.rootView?.statusLabel.stringValue = "편집 화면을 여는 중입니다."
                self.webView?.load(URLRequest(url: URL(string: "http://127.0.0.1:\(self.port)/")!))
                self.refreshTimer = nil
            } else if ready {
                self.rootView?.statusLabel.stringValue = "서버는 켜졌지만 편집 화면을 열지 못했습니다. 앱을 다시 열어 주세요."
                self.showFolderButton(true)
            } else {
                self.rootView?.statusLabel.stringValue = "서버가 응답하지 않습니다. 잠시 뒤 앱을 다시 열어 주세요."
            }
        }
    }

    private func ensureUiBuilt(root: URL) {
        let dist = root.appendingPathComponent("app/dist/index.html")
        if (try? Data(contentsOf: dist)) != nil {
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
        let logURL = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("smartpic-server.log")
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        if let handle = try? FileHandle(forWritingTo: logURL) {
            process.standardOutput = handle
            process.standardError = handle
        } else {
            process.standardOutput = FileHandle.nullDevice
            process.standardError = FileHandle.nullDevice
        }
        try process.run()
        serverProcess = process
    }

    private func guiEnvironment() -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        let extra = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        env["PATH"] = extra + ":" + (env["PATH"] ?? "")
        return env
    }

    /// 첫 화면이 실제 편집 화면인지 확인합니다. 오류 글만 오면 성공으로 보지 않습니다.
    private func editorPageIsReady() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:\(port)/") else { return false }
        let semaphore = DispatchSemaphore(value: 0)
        var ok = false
        URLSession.shared.dataTask(with: url) { data, response, _ in
            if let http = response as? HTTPURLResponse,
               http.statusCode == 200,
               let data,
               let text = String(data: data, encoding: .utf8),
               text.contains("id=\"root\"") {
                ok = true
            }
            semaphore.signal()
        }.resume()
        _ = semaphore.wait(timeout: .now() + 3)
        return ok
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

    private func showFolderButton(_ visible: Bool) {
        DispatchQueue.main.async {
            self.rootView?.folderButton.isHidden = !visible
        }
    }
}
