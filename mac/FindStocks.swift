// find-stocks – natives macOS-Fenster um die lokale Web-App (http://127.0.0.1:8765).
//
// Gleiches Verhalten wie die bisherige „Aktien Screener“-App: Health-Check, Start-Overlay
// mit Spinner/Retry/Startprotokoll, Fenster schließen beendet nicht, Dock-Klick holt das
// Fenster zurück. Den Server besitzt Docker (Container find_stocks, restart: unless-stopped);
// die App startet ihn bei Bedarf über run.sh --app und beendet ihn nie.
//
// Bauen und installieren: bash mac/build.sh --install

import Cocoa
import WebKit

private let applicationURL = URL(string: "http://127.0.0.1:8765")!
private let healthURL = URL(string: "http://127.0.0.1:8765/api/overview")!
// Links nach außen, die das System öffnen darf (webcal: Kalender-Abo der Dividenden-Termine)
private let externalSchemes: Set<String> = ["https", "http", "mailto", "webcal"]
private let backgroundColor = NSColor(red: 0.043, green: 0.047, blue: 0.055, alpha: 1)

/// Unsichtbarer Streifen über der Web-Ansicht, damit sich das Fenster an der
/// transparenten Titelleiste verschieben lässt (Doppelklick = Zoomen).
final class DragStrip: NSView {
    override func mouseDown(with event: NSEvent) {
        if event.clickCount == 2 { window?.performZoom(nil) } else { window?.performDrag(with: event) }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var overlay: NSView!
    private var message: NSTextField!
    private var spinner: NSProgressIndicator!
    private var retryButton: NSButton!
    private var starting = false
    private var startupProcess: Process?
    private var loadedBuild: String?
    private let logURL = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Logs/find-stocks/startup.log")

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        buildWindow()
        start()
    }

    /// Beim Zurückholen des Fensters prüfen, ob der Server eine neue Version hat (nach Update oder Docker-Neubau),
    /// und dann ohne Cache neu laden. So zeigt das Fenster nie eine alte Seite.
    func applicationDidBecomeActive(_ notification: Notification) {
        guard !starting, overlay != nil, overlay.isHidden else { return }
        checkBuild(reloadIfChanged: true)
    }

    private func checkBuild(reloadIfChanged: Bool) {
        var request = URLRequest(url: applicationURL.appendingPathComponent("api/version"))
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.timeoutInterval = 3
        URLSession.shared.dataTask(with: request) { [weak self] data, _, _ in
            guard let self, let data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let build = obj["build"] as? String else { return }
            DispatchQueue.main.async {
                if reloadIfChanged, let old = self.loadedBuild, old != build { self.webView.reloadFromOrigin() }
                self.loadedBuild = build
            }
        }.resume()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationWillTerminate(_ notification: Notification) {
        // Nur den Start-Helfer stoppen, nie den Docker-Dienst (der Tageslauf soll weiterlaufen).
        if startupProcess?.isRunning == true { startupProcess?.terminate() }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        return true
    }

    // MARK: Menü

    private func buildMenu() {
        let menu = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Über find-stocks", action: #selector(showAbout), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Ausblenden", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "find-stocks beenden", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        menu.addItem(appItem)

        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "Bearbeiten")
        for (title, action, key) in [
            ("Widerrufen", "undo:", "z"), ("Ausschneiden", "cut:", "x"),
            ("Kopieren", "copy:", "c"), ("Einfügen", "paste:", "v"),
            ("Alles auswählen", "selectAll:", "a")
        ] {
            editMenu.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        editItem.submenu = editMenu
        menu.addItem(editItem)

        let viewItem = NSMenuItem()
        let viewMenu = NSMenu(title: "Ansicht")
        viewMenu.addItem(withTitle: "Neu laden", action: #selector(reload), keyEquivalent: "r")
        viewMenu.addItem(withTitle: "Im Browser öffnen", action: #selector(openBrowser), keyEquivalent: "")
        viewMenu.addItem(withTitle: "Startprotokoll öffnen", action: #selector(openLog), keyEquivalent: "")
        viewItem.submenu = viewMenu
        menu.addItem(viewItem)

        // Gehe zu: dieselben Kürzel wie in der Web-App (app.js, fsKey). Die Seite fängt die Tasten meist selbst ab,
        // das Menü macht sie sichtbar und springt ein, falls die Seite sie nicht bekommt.
        let goItem = NSMenuItem()
        let goMenu = NSMenu(title: "Gehe zu")
        for (i, title) in ["Heute", "Kern", "Depot", "Screener", "Markt", "Rechner"].enumerated() {
            let item = goMenu.addItem(withTitle: title, action: #selector(runShortcut(_:)), keyEquivalent: "\(i + 1)")
            item.representedObject = "area\(i + 1)"
        }
        goMenu.addItem(.separator())
        for (title, cmd, key, mods) in [
            ("Nächster Unterteil", "next", String(UnicodeScalar(NSRightArrowFunctionKey)!), NSEvent.ModifierFlags([.command, .option])),
            ("Voriger Unterteil", "prev", String(UnicodeScalar(NSLeftArrowFunctionKey)!), NSEvent.ModifierFlags([.command, .option])),
            ("Suche", "search", "k", NSEvent.ModifierFlags.command),
            ("Einstellungen", "settings", ",", NSEvent.ModifierFlags.command),
            ("Alle Tastenkürzel", "help", "?", NSEvent.ModifierFlags.command)
        ] {
            let item = goMenu.addItem(withTitle: title, action: #selector(runShortcut(_:)), keyEquivalent: key)
            item.keyEquivalentModifierMask = mods
            item.representedObject = cmd
        }
        goItem.submenu = goMenu
        menu.addItem(goItem)

        let windowItem = NSMenuItem()
        let windowMenu = NSMenu(title: "Fenster")
        windowMenu.addItem(withTitle: "Minimieren", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Schließen", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowItem.submenu = windowMenu
        menu.addItem(windowItem)
        NSApp.windowsMenu = windowMenu
        NSApp.mainMenu = menu
    }

    // MARK: Fenster

    private func buildWindow() {
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1240, height: 900),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "find-stocks"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = backgroundColor
        window.minSize = NSSize(width: 420, height: 700)
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("FindStocksMainWindow")

        let content = NSView()
        window.contentView = content

        let config = WKWebViewConfiguration()
        // Platz für die Ampel-Knöpfe der transparenten Titelleiste.
        let css = ".app{padding-top:44px !important}"
        config.userContentController.addUserScript(WKUserScript(
            source: "var s=document.createElement('style');s.textContent='\(css)';document.documentElement.appendChild(s);",
            injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        webView = WKWebView(frame: .zero, configuration: config)
        webView.setValue(false, forKey: "drawsBackground")  // kein weißes Aufblitzen
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true
        webView.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(webView)

        // Start-Overlay im Glas-Look
        let glass = NSVisualEffectView()
        glass.material = .hudWindow
        glass.blendingMode = .withinWindow
        glass.state = .active
        overlay = glass
        overlay.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(overlay)

        let drag = DragStrip()
        drag.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(drag)

        for view in [webView!, overlay!] {
            NSLayoutConstraint.activate([
                view.leadingAnchor.constraint(equalTo: content.leadingAnchor),
                view.trailingAnchor.constraint(equalTo: content.trailingAnchor),
                view.topAnchor.constraint(equalTo: content.topAnchor),
                view.bottomAnchor.constraint(equalTo: content.bottomAnchor)
            ])
        }
        NSLayoutConstraint.activate([
            drag.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 80),
            drag.trailingAnchor.constraint(equalTo: content.trailingAnchor),
            drag.topAnchor.constraint(equalTo: content.topAnchor),
            drag.heightAnchor.constraint(equalToConstant: 28)
        ])

        let title = NSTextField(labelWithString: "find-stocks")
        title.font = .systemFont(ofSize: 30, weight: .light)
        spinner = NSProgressIndicator()
        spinner.style = .spinning
        spinner.controlSize = .regular
        message = NSTextField(wrappingLabelWithString: "find-stocks wird geöffnet …")
        message.alignment = .center
        message.textColor = .secondaryLabelColor
        retryButton = NSButton(title: "Erneut versuchen", target: self, action: #selector(retry))
        retryButton.isHidden = true
        let logButton = NSButton(title: "Startprotokoll öffnen", target: self, action: #selector(openLog))
        let stack = NSStackView(views: [title, spinner, message, retryButton, logButton])
        stack.orientation = .vertical
        stack.spacing = 18
        stack.translatesAutoresizingMaskIntoConstraints = false
        overlay.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: overlay.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: overlay.centerYAnchor),
            message.widthAnchor.constraint(equalToConstant: 360)
        ])
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    // MARK: Start

    private func status(_ text: String) {
        DispatchQueue.main.async { self.message.stringValue = text }
    }


    private func healthy() -> Bool {
        let semaphore = DispatchSemaphore(value: 0)
        var result = false
        var request = URLRequest(url: healthURL)
        request.timeoutInterval = 3
        request.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: request) { data, response, _ in
            defer { semaphore.signal() }
            // 200 mit Profil-Liste = bereit. Ohne Profil antwortet der Server mit einem
            // JSON-Fehler; auch dann läuft er, und die Oberfläche bietet „Profil anlegen“.
            guard response is HTTPURLResponse, let data = data,
                  let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  body["profiles"] != nil || body["error"] != nil
            else { return }
            result = true
        }.resume()
        semaphore.wait()
        return result
    }

    private func projectDirectory() throws -> URL {
        let bundledProject = Bundle.main.bundleURL.deletingLastPathComponent()
        if FileManager.default.fileExists(atPath: bundledProject.appendingPathComponent("docker-compose.yml").path) {
            return bundledProject
        }
        if let resource = Bundle.main.url(forResource: "project-path", withExtension: "txt"),
           let path = try? String(contentsOf: resource, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines),
           FileManager.default.fileExists(atPath: URL(fileURLWithPath: path).appendingPathComponent("docker-compose.yml").path) {
            return URL(fileURLWithPath: path)
        }
        throw NSError(domain: "find-stocks", code: 1, userInfo: [NSLocalizedDescriptionKey:
            "Der Projektordner wurde verschoben. Bitte die App mit bash mac/build.sh --install neu erstellen."])
    }

    private func command(_ executable: String, _ arguments: [String], in directory: URL? = nil,
                         log: FileHandle) throws -> Int32 {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = arguments
        process.currentDirectoryURL = directory
        var environment = ProcessInfo.processInfo.environment
        // Der Finder vererbt nicht den PATH der Shell.
        environment["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/Applications/Docker.app/Contents/Resources/bin:" + (environment["PATH"] ?? "")
        process.environment = environment
        process.standardOutput = log
        process.standardError = log
        DispatchQueue.main.sync { self.startupProcess = process }
        try process.run()
        process.waitUntilExit()
        return process.terminationStatus
    }

    private func start() {
        guard !starting else { return }
        starting = true
        overlay.isHidden = false
        retryButton.isHidden = true
        spinner.startAnimation(nil)
        message.stringValue = "find-stocks wird geöffnet …"
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                try FileManager.default.createDirectory(at: self.logURL.deletingLastPathComponent(),
                                                        withIntermediateDirectories: true)
                try Data("\n=== App-Start \(Date()) ===\n".utf8).write(to: self.logURL)
                let log = try FileHandle(forWritingTo: self.logURL)
                log.seekToEndOfFile()
                defer { try? log.close() }
                if !self.healthy() {
                    let project = try self.projectDirectory()
                    self.status("Docker wird gestartet …")
                    _ = try self.command("/usr/bin/open", ["-g", "-a", "Docker"], log: log)
                    var dockerReady = false
                    for _ in 0..<45 {
                        if try self.command("/usr/bin/env", ["docker", "info", "--format", "{{.ServerVersion}}"], log: log) == 0 {
                            dockerReady = true
                            break
                        }
                        Thread.sleep(forTimeInterval: 2)
                    }
                    guard dockerReady else {
                        throw NSError(domain: "find-stocks", code: 2, userInfo: [NSLocalizedDescriptionKey:
                            "Docker Desktop ist nicht bereit. Bitte Docker Desktop öffnen und erneut versuchen."])
                    }
                    self.status("find-stocks startet. Beim ersten Start wird das Image gebaut, das kann einige Minuten dauern …")
                    let exitCode = try self.command("/bin/bash", [project.appendingPathComponent("run.sh").path, "--app"],
                                                    in: project, log: log)
                    guard exitCode == 0, self.healthy() else {
                        throw NSError(domain: "find-stocks", code: 3, userInfo: [NSLocalizedDescriptionKey:
                            "find-stocks konnte nicht gestartet werden. Details stehen im Startprotokoll."])
                    }
                }
                DispatchQueue.main.async {
                    self.starting = false
                    self.startupProcess = nil
                    self.webView.load(URLRequest(url: applicationURL))
                }
            } catch {
                DispatchQueue.main.async { self.showError(error.localizedDescription) }
            }
        }
    }

    private func showError(_ text: String) {
        starting = false
        startupProcess = nil
        overlay.isHidden = false
        spinner.stopAnimation(nil)
        message.stringValue = text
        retryButton.isHidden = false
    }

    // MARK: WebKit

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        checkBuild(reloadIfChanged: false)
        overlay.isHidden = true
        spinner.stopAnimation(nil)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { showError("find-stocks ist nicht erreichbar. Bitte erneut versuchen.") }
    }

    private func isInternal(_ url: URL) -> Bool {
        ["127.0.0.1", "localhost"].contains(url.host ?? "") && url.port == applicationURL.port
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        if isInternal(url) {
            if navigationAction.targetFrame == nil { webView.load(navigationAction.request) }
            decisionHandler(navigationAction.targetFrame == nil ? .cancel : .allow)
        } else {
            if externalSchemes.contains(url.scheme?.lowercased() ?? "") { NSWorkspace.shared.open(url) }
            decisionHandler(.cancel)
        }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url {
            if isInternal(url) {
                webView.load(navigationAction.request)
            } else if externalSchemes.contains(url.scheme?.lowercased() ?? "") {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage text: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = text
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Abbrechen")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage text: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = text
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        field.stringValue = defaultText ?? ""
        alert.accessoryView = field
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Abbrechen")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn ? field.stringValue : nil) }
    }

    // MARK: Aktionen

    @objc private func retry() { start() }
    @objc private func reload() {
        if !starting && !overlay.isHidden { start() } else if overlay.isHidden { webView.reloadFromOrigin() }
    }
    @objc private func runShortcut(_ sender: NSMenuItem) {
        guard let cmd = sender.representedObject as? String else { return }
        webView.evaluateJavaScript("window.fsKey && window.fsKey('\(cmd)')", completionHandler: nil)
    }
    @objc private func openBrowser() { NSWorkspace.shared.open(applicationURL) }
    @objc private func openLog() {
        if FileManager.default.fileExists(atPath: logURL.path) { NSWorkspace.shared.open(logURL) }
    }
    @objc private func showAbout() {
        NSApp.orderFrontStandardAboutPanel(options: [
            .applicationName: "find-stocks",
            .credits: NSAttributedString(string: "Long/Short-Screener auf deinem Mac.\nDer Server läuft lokal über Docker Desktop.\nKeine Anlageberatung.")
        ])
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.setActivationPolicy(.regular)
app.delegate = delegate
app.run()
