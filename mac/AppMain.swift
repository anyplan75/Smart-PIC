import Cocoa
import Darwin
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

/// 편집 화면을 창 전체에 두고, 폴더를 고를 때만 얇은 줄을 보여 줍니다.
final class MacRootView: NSView {
    let banner = NSView()
    let statusLabel = NSTextField(labelWithString: "서버를 켜는 중입니다.")
    let folderButton = NSButton(title: "Smart-PIC 폴더 고르기", target: nil, action: nil)
    let webView: WKWebView
    var showsBanner = true

    init(webView: WKWebView) {
        self.webView = webView
        super.init(frame: .zero)
        wantsLayer = true
        layer?.backgroundColor = NSColor(srgbRed: 17 / 255, green: 17 / 255, blue: 17 / 255, alpha: 1).cgColor

        banner.wantsLayer = true
        banner.layer?.backgroundColor = NSColor(srgbRed: 26 / 255, green: 26 / 255, blue: 26 / 255, alpha: 1).cgColor
        banner.layer?.borderWidth = 1
        banner.layer?.borderColor = NSColor(srgbRed: 46 / 255, green: 46 / 255, blue: 46 / 255, alpha: 1).cgColor

        statusLabel.textColor = NSColor(srgbRed: 154 / 255, green: 154 / 255, blue: 154 / 255, alpha: 1)
        statusLabel.font = NSFont.systemFont(ofSize: 13)
        folderButton.bezelStyle = .rounded
        folderButton.isHidden = true

        banner.addSubview(statusLabel)
        banner.addSubview(folderButton)
        addSubview(banner)
        addSubview(webView)
    }

    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        let bannerHeight: CGFloat = showsBanner ? 40 : 0
        banner.isHidden = !showsBanner
        banner.frame = NSRect(x: 0, y: bounds.height - bannerHeight, width: bounds.width, height: bannerHeight)
        webView.frame = NSRect(x: 0, y: 0, width: bounds.width, height: max(0, bounds.height - bannerHeight))
        folderButton.frame = NSRect(x: max(12, bounds.width - 190), y: 6, width: 170, height: 28)
        statusLabel.frame = NSRect(x: 16, y: 10, width: max(80, bounds.width - 220), height: 20)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    private var window: NSWindow?
    private var rootView: MacRootView?
    private var webView: WKWebView?
    private var serverProcess: Process?
    private var serverPID: pid_t = 0
    private var startedServer = false
    private var refreshTimer: Timer?
    private var scopedRoot: URL?
    private var scopedSaveDir: URL?
    private var scopedPhotoDir: URL?
    private var saveDirFD: Int32 = -1
    private var projectRootURL: URL?
    private let port = 43300
    /// 예전에 쓰던 서버 번호입니다. 남아 있는 옛 서버만 끌 때 봅니다.
    private let legacyPort = 8765
    private let bookmarkKey = "smartpic.projectRootBookmark"
    private let saveBookmarkKey = "smartpic.cutSaveBookmark"
    private let darkBackground = NSColor(srgbRed: 17 / 255, green: 17 / 255, blue: 17 / 255, alpha: 1)

    func applicationDidFinishLaunching(_ notification: Notification) {
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 820),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Smart-PIC"
        window.minSize = NSSize(width: 900, height: 640)
        window.backgroundColor = darkBackground
        window.center()

        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "smartpic")
        let web = WKWebView(frame: .zero, configuration: config)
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
        showBanner(false)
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
            if serverPID > 0 {
                kill(serverPID, SIGTERM)
            }
            // 번호가 43300으로 바뀐 뒤에도, 이 앱이 켠 서버를 놓치지 않고 끕니다.
            stopSmartPicServersOnOurPorts()
        }
        scopedRoot?.stopAccessingSecurityScopedResource()
        scopedSaveDir?.stopAccessingSecurityScopedResource()
        scopedPhotoDir?.stopAccessingSecurityScopedResource()
        if saveDirFD >= 0 {
            close(saveDirFD)
            saveDirFD = -1
        }
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "smartpic",
              let body = message.body as? [String: Any],
              let action = body["action"] as? String else {
            return
        }
        if action == "chooseCutSaveFolder" {
            chooseCutSaveFolder()
        } else if action == "choosePhotoFolder" {
            choosePhotoFolder()
        } else if action == "copyCuts", let projectId = body["projectId"] as? String {
            copyProjectCuts(projectId: projectId)
        }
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
        projectRootURL = root
        let python = root.appendingPathComponent(".venv/bin/python")
        if !FileManager.default.isReadableFile(atPath: python.path) {
            showStatus("맥 준비가 아직입니다. Python 가상환경이 없습니다.")
            showFolderButton(true)
            return
        }

        ensureUiBuilt(root: root)
        ensureGeminiModule(root: root, python: python)
        ensureSavePermission(allowPrompt: true)

        if !serverIsHealthy() {
            stopUnresponsiveSmartPicServer()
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
        if ready {
            self.applyCutSaveFolder()
        }
        let pageReady = ready && editorPageIsReady()
        DispatchQueue.main.async {
            if pageReady {
                self.rootView?.statusLabel.stringValue = "편집 화면을 여는 중입니다."
                let startPath = ProcessInfo.processInfo.environment["SMARTPIC_UI_PATH"] ?? "/"
                self.webView?.load(URLRequest(url: URL(string: "http://127.0.0.1:\(self.port)\(startPath)")!))
                self.refreshTimer = nil
            } else if ready {
                self.rootView?.statusLabel.stringValue = "서버는 켜졌지만 편집 화면을 열지 못했습니다. 앱을 다시 열어 주세요."
                self.showFolderButton(true)
            } else {
                self.rootView?.statusLabel.stringValue = "서버가 응답하지 않습니다. 잠시 뒤 앱을 다시 열어 주세요."
            }
        }
    }

    private func ensureGeminiModule(root: URL, python: URL) {
        let script = root.appendingPathComponent("scripts/ensure_gemini_module.py")
        guard FileManager.default.isReadableFile(atPath: script.path) else { return }
        let process = Process()
        process.executableURL = python
        process.arguments = [script.path]
        process.currentDirectoryURL = root
        process.environment = guiEnvironment()
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
            process.waitUntilExit()
        } catch {
            return
        }
    }

    private func ensureUiBuilt(root: URL) {
        let dist = root.appendingPathComponent("app/dist/index.html")
        let source = root.appendingPathComponent("app/src/App.jsx")
        let distDate = (try? FileManager.default.attributesOfItem(atPath: dist.path)[.modificationDate] as? Date) ?? Date.distantPast
        let sourceDate = (try? FileManager.default.attributesOfItem(atPath: source.path)[.modificationDate] as? Date) ?? Date.distantPast
        if FileManager.default.fileExists(atPath: dist.path), distDate >= sourceDate {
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
        inheritSaveFolder()
        var env = guiEnvironment()
        env["SMARTPIC_HOST"] = "127.0.0.1"
        env["SMARTPIC_PORT"] = String(port)
        env["SMARTPIC_PERSONAL"] = "1"
        env["SMARTPIC_REAL_HOME"] = realHome().path
        env["SMARTPIC_CUT_SAVE_DIR"] = currentSaveDir().path
        if saveDirFD >= 0 {
            env["SMARTPIC_CUT_SAVE_FD"] = String(saveDirFD)
        }
        FileManager.default.changeCurrentDirectoryPath(root.path)
        let logURL = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("smartpic-server.log")
        FileManager.default.createFile(atPath: logURL.path, contents: nil)
        let logFD = open(logURL.path, O_WRONLY | O_CREAT | O_TRUNC, 0o644)

        var argv: [UnsafeMutablePointer<CChar>?] = [
            strdup(python.path),
            strdup("-m"),
            strdup("server.main"),
            nil,
        ]
        var envp: [UnsafeMutablePointer<CChar>?] = env.map { strdup("\($0.key)=\($0.value)") }
        envp.append(nil)

        var fileActions: posix_spawn_file_actions_t? = nil
        posix_spawn_file_actions_init(&fileActions)
        if logFD >= 0 {
            posix_spawn_file_actions_adddup2(&fileActions, logFD, STDOUT_FILENO)
            posix_spawn_file_actions_adddup2(&fileActions, logFD, STDERR_FILENO)
        }
        var pid: pid_t = 0
        let spawned = posix_spawn(&pid, python.path, &fileActions, nil, &argv, &envp)
        posix_spawn_file_actions_destroy(&fileActions)
        if logFD >= 0 {
            close(logFD)
        }
        for item in argv { free(item) }
        for item in envp { free(item) }
        if spawned != 0 {
            throw NSError(domain: "SmartPIC", code: Int(spawned), userInfo: [NSLocalizedDescriptionKey: "서버를 켜지 못했습니다."])
        }
        serverPID = pid
        serverProcess = nil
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

    /// 명령줄에 Smart-PIC 서버가 보이는지 봅니다.
    /// 맥 앱은 `python -m server.main`으로 켜므로, 번호가 명령줄에 없어도 우리 서버입니다.
    /// 지금 서버 번호 43300과, 예전에 남은 8765를 함께 봅니다.
    private func isSmartPicServerCommand(_ command: String) -> Bool {
        if command.contains("server.main") {
            return true
        }
        let mentionsOurPort = command.contains(String(port)) || command.contains(String(legacyPort))
        return command.contains("uvicorn") && mentionsOurPort
    }

    /// 포트는 잡고 있지만 응답하지 않는 Smart-PIC 서버만 끕니다.
    /// 지금 번호는 43300이고, 예전에 남은 8765 서버도 같이 끕니다.
    /// TestFlight 맥 앱은 보안 상자 안이라 lsof와 ps를 쓰지 않고, 프로세스 목록을 직접 읽습니다.
    private func stopUnresponsiveSmartPicServer() {
        stopSmartPicServersOnOurPorts()
    }

    private func stopSmartPicServersOnOurPorts() {
        for pid in allProcessIDs() {
            let command = processArguments(pid: pid)
            guard isSmartPicServerCommand(command) else { continue }
            kill(pid, SIGTERM)
            Thread.sleep(forTimeInterval: 0.4)
            if kill(pid, 0) == 0 {
                kill(pid, SIGKILL)
            }
        }
    }

    private func allProcessIDs() -> [pid_t] {
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_ALL, 0]
        var size = 0
        guard sysctl(&mib, u_int(mib.count), nil, &size, nil, 0) == 0, size > 0 else { return [] }
        let count = size / MemoryLayout<kinfo_proc>.stride
        var procs = [kinfo_proc](repeating: kinfo_proc(), count: max(count, 1))
        let rc = procs.withUnsafeMutableBytes { raw -> Int32 in
            sysctl(&mib, u_int(mib.count), raw.baseAddress, &size, nil, 0)
        }
        guard rc == 0 else { return [] }
        let actual = size / MemoryLayout<kinfo_proc>.stride
        return procs.prefix(actual).map(\.kp_proc.p_pid).filter { $0 > 1 }
    }

    private func processArguments(pid: pid_t) -> String {
        var mib: [Int32] = [CTL_KERN, KERN_PROCARGS2, pid]
        var size = 0
        guard sysctl(&mib, 3, nil, &size, nil, 0) == 0, size > 0 else { return "" }
        var buffer = [UInt8](repeating: 0, count: size)
        let rc = buffer.withUnsafeMutableBytes { raw -> Int32 in
            sysctl(&mib, 3, raw.baseAddress, &size, nil, 0)
        }
        guard rc == 0 else { return "" }
        return String(decoding: buffer.prefix(size), as: UTF8.self)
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

    /// 보안 상자 안의 가짜 집이 아니라, 이 맥 사용자의 실제 집입니다.
    private func realHome() -> URL {
        if let pw = getpwuid(getuid()) {
            return URL(fileURLWithPath: String(cString: pw.pointee.pw_dir), isDirectory: true)
        }
        return URL(fileURLWithPath: "/Users/\(NSUserName())", isDirectory: true)
    }

    private func isSandboxed() -> Bool {
        NSHomeDirectory().contains("/Library/Containers/")
    }

    /// 실제 동영상 폴더 안의 Smart PIC 입니다. 보안 상자 안의 가짜 집이 아닙니다.
    private func defaultCutSaveDir() -> URL {
        realHome().appendingPathComponent("Movies", isDirectory: true).appendingPathComponent("Smart PIC", isDirectory: true)
    }

    /// 예전에 남은 사진 폴더와 그 안의 Smart PIC 입니다.
    private func picturesDir() -> URL {
        realHome().appendingPathComponent("Pictures", isDirectory: true)
    }

    private func oldPicturesSaveDir() -> URL {
        picturesDir().appendingPathComponent("Smart PIC", isDirectory: true)
    }

    private func isLeftoverPicturesPath(_ url: URL) -> Bool {
        let path = url.standardizedFileURL.path
        return path == picturesDir().standardizedFileURL.path || path == oldPicturesSaveDir().standardizedFileURL.path
    }

    private func currentSaveDir() -> URL {
        if let scoped = scopedSaveDir, !isLeftoverPicturesPath(scoped) {
            return scoped
        }
        return defaultCutSaveDir()
    }

    private func normalizeSaveChoice(_ url: URL) -> URL {
        if url.lastPathComponent == "Movies" || url.lastPathComponent == "Pictures" {
            return url.appendingPathComponent("Smart PIC", isDirectory: true)
        }
        return url
    }

    private func inheritSaveFolder() {
        let folder = currentSaveDir()
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        if saveDirFD >= 0 {
            close(saveDirFD)
            saveDirFD = -1
        }
        let fd = open(folder.path, O_RDONLY)
        if fd >= 0 {
            _ = fcntl(fd, F_SETFD, 0)
            saveDirFD = fd
        }
    }

    /// 보안 상자에서는 폴더 고르기로 동영상 폴더 권한을 받고, 다음에도 그 권한을 씁니다.
    private func ensureSavePermission(allowPrompt: Bool) {
        if let bookmarked = loadBookmarkedSaveDir() {
            // 예전에 남은 사진 폴더 경로는 동영상 폴더의 Smart PIC 로 바꿉니다.
            if isLeftoverPicturesPath(bookmarked) {
                scopedSaveDir?.stopAccessingSecurityScopedResource()
                scopedSaveDir = nil
                UserDefaults.standard.removeObject(forKey: saveBookmarkKey)
            } else {
                inheritSaveFolder()
                return
            }
        }
        if isSandboxed() && allowPrompt, let chosen = askForSaveFolder() {
            var folder = normalizeSaveChoice(chosen)
            if isLeftoverPicturesPath(chosen) || isLeftoverPicturesPath(folder) {
                folder = defaultCutSaveDir()
            }
            _ = chosen.startAccessingSecurityScopedResource()
            _ = folder.startAccessingSecurityScopedResource()
            scopedSaveDir = folder
            saveCutSaveBookmark(for: folder)
        }
        inheritSaveFolder()
    }

    private func askForSaveFolder() -> URL? {
        let semaphore = DispatchSemaphore(value: 0)
        var chosen: URL?
        DispatchQueue.main.async {
            let panel = NSOpenPanel()
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.allowsMultipleSelection = false
            panel.canCreateDirectories = true
            panel.message = "촬영 컷을 넣을 폴더를 고르세요. 기본은 동영상 폴더의 Smart PIC 입니다."
            panel.prompt = "이 폴더 사용"
            panel.directoryURL = self.realHome().appendingPathComponent("Movies", isDirectory: true)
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

    private func loadBookmarkedSaveDir() -> URL? {
        guard let data = UserDefaults.standard.data(forKey: saveBookmarkKey) else {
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
        scopedSaveDir?.stopAccessingSecurityScopedResource()
        _ = url.startAccessingSecurityScopedResource()
        scopedSaveDir = url
        if stale {
            saveCutSaveBookmark(for: url)
        }
        return url
    }

    private func saveCutSaveBookmark(for url: URL) {
        guard let data = try? url.bookmarkData(
            options: [.withSecurityScope],
            includingResourceValuesForKeys: nil,
            relativeTo: nil
        ) else {
            return
        }
        UserDefaults.standard.set(data, forKey: saveBookmarkKey)
    }

    /// 저장 폴더를 만들고, 서버에 지금 쓰는 실제 위치를 알려 줍니다.
    private func applyCutSaveFolder() {
        if scopedSaveDir == nil {
            _ = loadBookmarkedSaveDir()
        }
        inheritSaveFolder()
        postCutSaveDir(currentSaveDir().path)
    }

    private func postCutSaveDir(_ path: String) {
        guard let url = URL(string: "http://127.0.0.1:\(port)/ui/cut-save") else { return }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["path": path])
        let semaphore = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: request) { _, _, _ in
            semaphore.signal()
        }.resume()
        _ = semaphore.wait(timeout: .now() + 5)
    }

    private func choosePhotoFolder() {
        DispatchQueue.main.async {
            let panel = NSOpenPanel()
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.allowsMultipleSelection = false
            panel.message = "긴 영상에 쓸 사진 폴더를 고르세요."
            panel.prompt = "이 폴더 사용"
            panel.directoryURL = self.scopedPhotoDir ?? self.realHome().appendingPathComponent("Pictures", isDirectory: true)
            panel.begin { result in
                guard result == .OK, let chosen = panel.url else { return }
                self.scopedPhotoDir?.stopAccessingSecurityScopedResource()
                _ = chosen.startAccessingSecurityScopedResource()
                self.scopedPhotoDir = chosen
                DispatchQueue.global(qos: .userInitiated).async {
                    self.postPhotoFolder(chosen.path)
                    DispatchQueue.main.async {
                        self.webView?.evaluateJavaScript("window.dispatchEvent(new Event('smartpic-photo-folder'))", completionHandler: nil)
                    }
                }
            }
        }
    }

    private func postPhotoFolder(_ path: String) {
        guard let url = URL(string: "http://127.0.0.1:\(port)/ui/photo-folder") else { return }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["path": path])
        let semaphore = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: request) { _, _, _ in
            semaphore.signal()
        }.resume()
        _ = semaphore.wait(timeout: .now() + 5)
    }

    private func chooseCutSaveFolder() {
        DispatchQueue.main.async {
            let panel = NSOpenPanel()
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.allowsMultipleSelection = false
            panel.canCreateDirectories = true
            panel.message = "촬영 컷을 넣을 폴더를 고르세요. 기본은 동영상 폴더의 Smart PIC 입니다."
            panel.prompt = "이 폴더 사용"
            panel.directoryURL = self.scopedSaveDir ?? self.realHome().appendingPathComponent("Movies", isDirectory: true)
            panel.begin { result in
                guard result == .OK, let chosen = panel.url else { return }
                var folder = self.normalizeSaveChoice(chosen)
                if self.isLeftoverPicturesPath(chosen) || self.isLeftoverPicturesPath(folder) {
                    folder = self.defaultCutSaveDir()
                }
                self.scopedSaveDir?.stopAccessingSecurityScopedResource()
                _ = chosen.startAccessingSecurityScopedResource()
                _ = folder.startAccessingSecurityScopedResource()
                self.scopedSaveDir = folder
                self.saveCutSaveBookmark(for: folder)
                self.inheritSaveFolder()
                DispatchQueue.global(qos: .userInitiated).async {
                    self.postCutSaveDir(folder.path)
                    DispatchQueue.main.async {
                        self.webView?.evaluateJavaScript("window.dispatchEvent(new Event('smartpic-save-folder'))", completionHandler: nil)
                    }
                }
            }
        }
    }

    /// 서버가 보안 상자 때문에 저장 폴더에 못 쓰면, 앱이 직접 컷 파일을 복사합니다.
    private func copyProjectCuts(projectId: String) {
        guard let root = projectRootURL else { return }
        let source = root.appendingPathComponent("projects/\(projectId)/output/cuts", isDirectory: true)
        let dest = currentSaveDir()
        try? FileManager.default.createDirectory(at: dest, withIntermediateDirectories: true)
        let files = (try? FileManager.default.contentsOfDirectory(at: source, includingPropertiesForKeys: nil)) ?? []
        for file in files where file.pathExtension.lowercased() == "mp4" {
            let target = dest.appendingPathComponent(file.lastPathComponent)
            try? FileManager.default.removeItem(at: target)
            try? FileManager.default.copyItem(at: file, to: target)
        }
    }

    private func showStatus(_ text: String) {
        DispatchQueue.main.async {
            self.rootView?.statusLabel.stringValue = text
            self.showBanner(true)
        }
    }

    private func showFolderButton(_ visible: Bool) {
        DispatchQueue.main.async {
            self.rootView?.folderButton.isHidden = !visible
            if visible {
                self.showBanner(true)
            }
        }
    }

    private func showBanner(_ visible: Bool) {
        DispatchQueue.main.async {
            self.rootView?.showsBanner = visible
            self.rootView?.needsLayout = true
        }
    }
}
