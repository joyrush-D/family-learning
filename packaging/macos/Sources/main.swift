// 一起成长桌面入口（内部候选）：AppKit 生命周期 + SwiftUI 原生每日工作台；富文档与次级旧功能经 WKWebView 打开本机原服务。关窗/退出只影响本窗口。
// 只有全新 Mac 上家长明确点击“安装后台”，或本入口安装的后台要更新/卸载时，才经包内运行时执行 backend.py；网页不获得任何原生桥接。
import AppKit
import ApplicationServices
import SwiftUI
import WebKit

let bundleID = Bundle.main.bundleIdentifier ?? "local.yiqichengzhang.desktop"
let environment = ProcessInfo.processInfo.environment
let smoke = CommandLine.arguments.contains("--smoke-test")
/// 仅测试：--smoke-test、原生界面且显式 FAMILY_DESKTOP_TEST_NO_ACTIVATE=1 时，验收不激活本 App、不抢家长桌面的前台与键盘；
/// 事件直接交给本测试窗口，每一步前后核对前台应用 PID 与启动时相同。正常 App 和其他测试模式行为不变。
let quietNativeTest = smoke && environment["FAMILY_DESKTOP_TEST_SURFACE"] == "native" && environment["FAMILY_DESKTOP_TEST_NO_ACTIVATE"] == "1"
let launchFrontPID = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? -1
/// 安静测试：直接记本 App 自己是否被激活（didBecomeActive 次数与时间），在 NSApplication.run 之前安装。
/// 家长在测试期间切换其他应用不算本 App 抢焦点，只记录 external_front_changed。
var ownActivationCount = 0
var ownActivationTimes: [Double] = []
func installOwnActivationProbe() {
    guard quietNativeTest else { return }
    NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
        ownActivationCount += 1; ownActivationTimes.append(Date().timeIntervalSince1970)
    }
}
func ownFocusState() -> [String: Any] {
    ["own_activation_count": ownActivationCount, "own_active_now": NSApp.isActive, "own_active_ever": ownActivationCount > 0,
     "own_activation_times": ownActivationTimes, "own_pid": ProcessInfo.processInfo.processIdentifier]
}
/// 安静模式把合成事件直接交给本测试窗口（不经应用事件队列的激活路径）；其他模式仍按原来投递到应用队列。
/// 显示窗口的唯一入口。正常与其他测试模式：原样 makeKeyAndOrderFront。安静原生测试：不前置、不激活、不在任何屏幕上出现——
/// 窗口全透明、不接收家长的真实鼠标、移到所有屏幕之外，只 orderBack 进窗口列表，使 SwiftUI 照常布局、命中与 cacheDisplay 快照；
/// 测试事件按窗口号直接交给它（deliverTestEvent）。这样的窗口服务器合成图（-window.png）不代表可见画面。
func presentTestWindow(_ w: NSWindow) {
    guard quietNativeTest else { w.makeKeyAndOrderFront(nil); return }
    w.alphaValue = 0
    w.ignoresMouseEvents = true
    let all = NSScreen.screens.map(\.frame).reduce(NSRect.zero) { $0.union($1) }
    w.setFrameOrigin(NSPoint(x: all.maxX + 4000, y: all.maxY + 4000))
    w.orderBack(nil)
    quietHide(w)
}
/// 安静测试守卫：任何本 App 窗口（主窗、自动 sheet、原件窗、登录窗）一旦移动、缩放、换屏、出现或成为 key，都立即恢复为
/// 全透明、不接真实鼠标、位于所有屏幕之外（sheet 跟随父窗口）。后续 center/setFrame/setContentSize 也不能把它带回家长屏幕。
var quietMoving = false
func quietHide(_ w: NSWindow) {
    guard quietNativeTest, !quietMoving else { return }
    quietMoving = true; defer { quietMoving = false }
    if w.alphaValue != 0 { w.alphaValue = 0 }
    if !w.ignoresMouseEvents { w.ignoresMouseEvents = true }
    if w.sheetParent == nil, NSScreen.screens.contains(where: { $0.frame.intersects(w.frame) }) {
        let all = NSScreen.screens.map(\.frame).reduce(NSRect.zero) { $0.union($1) }
        w.setFrameOrigin(NSPoint(x: all.maxX + 4000, y: all.maxY + 4000))
    }
}
func quietSweep() { if quietNativeTest { NSApp.windows.forEach(quietHide) } }
func installQuietGuards() {
    guard quietNativeTest else { return }
    for name in [NSWindow.didMoveNotification, NSWindow.didResizeNotification, NSWindow.didChangeScreenNotification,
                 NSWindow.didChangeOcclusionStateNotification, NSWindow.didBecomeKeyNotification, NSWindow.didBecomeMainNotification,
                 NSWindow.didExposeNotification] {
        NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { note in
            if let w = note.object as? NSWindow { quietHide(w) }
        }
    }
}
/// 每步可独立核对的全部本 App 窗口状态。
func quietWindowStates() -> [[String: Any]] {
    NSApp.windows.map { w in
        ["number": w.windowNumber, "title": w.title, "class": String(describing: type(of: w)), "frame": NSStringFromRect(w.frame),
         "alpha": Double(w.alphaValue), "ignores_mouse": w.ignoresMouseEvents, "visible": w.isVisible, "sheet": w.sheetParent != nil,
         "on_screen": NSScreen.screens.contains(where: { $0.frame.intersects(w.frame) })]
    }
}
/// 必要条件（技术共识）：每个可见的本 App 窗口都全透明且不接真实鼠标——家长看不到、点不到；前台 PID 另行逐步核对。
/// on_screen/frame 只作诊断（AppKit 可能把窗口约束回屏幕），离屏只是尽力而为，不作透明窗口的必要条件。
func quietWindowsHidden(_ states: [[String: Any]]) -> Bool {
    states.allSatisfy { st in (st["visible"] as? Bool) != true || ((st["alpha"] as? Double) == 0 && (st["ignores_mouse"] as? Bool) == true) }
}
/// 仅测试、只读：在后台线程经系统 AXUIElement 读本应用自己的无障碍子树（主线程须空闲以响应这些请求，不能在主线程同步调用）。
/// 返回是否受信、遍历数、首个 AX 错误码、与探针相交的元素和全部弹出/菜单按钮类元素（角色、值、标识、帧、可执行动作）。不执行任何动作。
func axAppDescribe(probe frame: NSRect, screenHeight: CGFloat) -> [String: Any] {
    let app = AXUIElementCreateApplication(getpid())
    AXUIElementSetMessagingTimeout(app, 1.0)
    var matches: [[String: Any]] = [], menuLike: [[String: Any]] = [], visited = 0, firstError: Int32 = 0
    let target = CGRect(x: frame.minX, y: screenHeight - frame.maxY, width: frame.width, height: frame.height)
    func attr(_ e: AXUIElement, _ name: String) -> CFTypeRef? {
        var v: CFTypeRef?
        let err = AXUIElementCopyAttributeValue(e, name as CFString, &v)
        if err != .success { if firstError == 0 && err != .noValue && err != .attributeUnsupported { firstError = err.rawValue }; return nil }
        return v
    }
    func walk(_ e: AXUIElement, _ depth: Int) {
        guard depth < 40, visited < 3000 else { return }
        visited += 1
        let role = attr(e, kAXRoleAttribute) as? String ?? ""
        var pos = CGPoint.zero, size = CGSize.zero
        if let p = attr(e, kAXPositionAttribute) { AXValueGetValue(p as! AXValue, .cgPoint, &pos) }
        if let z = attr(e, kAXSizeAttribute) { AXValueGetValue(z as! AXValue, .cgSize, &size) }
        let f = CGRect(origin: pos, size: size)
        var names: CFArray?
        _ = AXUIElementCopyActionNames(e, &names)
        let info: [String: Any] = ["role": role, "subrole": attr(e, kAXSubroleAttribute) as? String ?? "", "title": attr(e, kAXTitleAttribute) as? String ?? "",
                                   "description": attr(e, kAXDescriptionAttribute) as? String ?? "", "identifier": attr(e, kAXIdentifierAttribute) as? String ?? "",
                                   "value": attr(e, kAXValueAttribute).map { String(describing: $0) } ?? "", "frame_ax": NSStringFromRect(f),
                                   "actions": (names as? [String]) ?? []]
        if f.width > 0, f.height > 0, f.intersects(target), matches.count < 40 { matches.append(info) }
        if ["AXPopUpButton", "AXMenuButton", "AXComboBox"].contains(role), menuLike.count < 30 { menuLike.append(info) }
        if let kids = attr(e, kAXChildrenAttribute) as? [AXUIElement] { for k in kids { walk(k, depth + 1) } }
    }
    walk(app, 0)
    return ["trusted": AXIsProcessTrusted(), "visited": visited, "first_error": firstError, "matches": matches, "menu_like": menuLike]
}
func deliverTestEvent(_ e: NSEvent) {
    // 安静模式：鼠标事件走原应用事件队列（与正常测试同一路径）。分段控件、拖动手势按下后进入鼠标跟踪循环，从队列取后续拖动/松开；
    // 直接 window.sendEvent 绕过队列，跟踪循环收不到它们（Root 实测：分段与拖框都没生效）。键盘事件仍直接交给本测试窗口：
    // 未激活时没有 key window，经队列会被丢弃（Root 13 步已证实直交可用）。是否引起本 App 激活由逐步激活计数守卫判定。
    let mouse: Set<NSEvent.EventType> = [.leftMouseDown, .leftMouseUp, .leftMouseDragged, .rightMouseDown, .rightMouseUp, .mouseMoved]
    if quietNativeTest, !mouse.contains(e.type), let target = NSApp.window(withWindowNumber: e.windowNumber) { target.sendEvent(e) } else { NSApp.postEvent(e, atStart: false) }
}
let suggestedOrigin = "http://127.0.0.1:8765"

func defaultSupportDirectory() -> URL {
    FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent(bundleID, isDirectory: true)
}

func supportDirectory() -> URL {
    if let dir = environment["FAMILY_DESKTOP_SUPPORT_DIR"], !dir.isEmpty { return URL(fileURLWithPath: dir, isDirectory: true) }
    return defaultSupportDirectory()
}

// 桌面入口自己的 Support 目录只给本用户读写：目录 0700、设置文件 0600；不碰其他家庭配置或服务目录。
func preparePrivateSupport() throws {
    let dir = supportDirectory()
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: dir.path)
}

// --smoke-test 只用于虚构本地服务：必须另给独立 Support 目录和受信虚构 origin。测试时网页数据不落盘
// （不读写本用户默认会话的 Cookie/网页存储），不保存窗口位置；测试控制只从原生一侧执行，网页拿不到任何桥接。
let testOrigin: ServiceOrigin? = smoke ? environment["FAMILY_DESKTOP_TEST_ORIGIN"].flatMap(ServiceOrigin.parse) : nil

func testModeAllowed() -> Bool {
    guard let dir = environment["FAMILY_DESKTOP_SUPPORT_DIR"], !dir.isEmpty, testOrigin != nil else { return false }
    func real(_ url: URL) -> String { url.standardizedFileURL.resolvingSymlinksInPath().path }
    return real(URL(fileURLWithPath: dir, isDirectory: true)) != real(defaultSupportDirectory())
}

func emit(_ object: [String: Any]) {
    guard smoke else { return }
    // 网页返回值含 JSON 不能表示的内容时只报状态和文字描述，测试进程不因序列化中止。
    let safe: [String: Any] = JSONSerialization.isValidJSONObject(object) ? object : ["state": object["state"] as? String ?? "", "unserializable": String(describing: object)]
    guard let data = try? JSONSerialization.data(withJSONObject: safe, options: [.sortedKeys]) else { return }
    print(String(decoding: data, as: UTF8.self)); fflush(stdout)
}

struct DesktopConfig {
    let policy: DesktopPolicy?
    let problem: String  // 给家长看的说明，不含内部路径或文件格式
    let typed: String
    let externalHosts: [String]

    static let rule = "只接受这台 Mac 本机的地址：http(s)://127.0.0.1、[::1] 或 localhost 加端口，例如 \(suggestedOrigin)。"
    static var path: URL { supportDirectory().appendingPathComponent("desktop.json") }

    static func load() -> DesktopConfig {
        guard let data = try? Data(contentsOf: path) else {
            return DesktopConfig(policy: nil, problem: "", typed: suggestedOrigin, externalHosts: [])
        }
        let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        let hosts = (object?["external_hosts"] as? [String]) ?? []
        guard let text = object?["service_origin"] as? String, let origin = ServiceOrigin.parse(text) else {
            return DesktopConfig(policy: nil, problem: "已保存的地址不能使用，请重新填写。" + rule,
                                 typed: (object?["service_origin"] as? String) ?? suggestedOrigin, externalHosts: hosts)
        }
        return DesktopConfig(policy: DesktopPolicy(origin: origin, externalHosts: Set(hosts.map { $0.lowercased() })),
                             problem: "", typed: origin.string, externalHosts: hosts)
    }

    /// 只在确认是一起成长网页后保存；原外链白名单原样保留。
    static func save(_ origin: ServiceOrigin, externalHosts: [String]) -> Bool {
        var object: [String: Any] = ["service_origin": origin.string]
        if !externalHosts.isEmpty { object["external_hosts"] = externalHosts }
        guard let data = try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]) else { return false }
        do {
            try preparePrivateSupport()
            try data.write(to: path, options: .atomic)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: path.path)
            return true
        } catch { return false }
    }
}

enum ProbeResult: String { case family, notFamily = "not_family_service", tls = "tls_untrusted", unreachable }

// 只探测这一个地址是否在、是否确为一起成长网页；不探测其他端口，不启动任何进程。
func probe(_ origin: ServiceOrigin, _ done: @escaping @MainActor (ProbeResult) -> Void) {
    var request = URLRequest(url: origin.url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 3)
    request.httpMethod = "GET"
    let session = URLSession(configuration: .ephemeral)
    session.dataTask(with: request) { data, response, error in
        let http = response as? HTTPURLResponse
        let body = String(decoding: data ?? Data(), as: UTF8.self)
        let location = http?.value(forHTTPHeaderField: "Location") ?? ""
        let family = http.map { origin.matches($0.url) && ((200..<300).contains($0.statusCode) && body.contains("app.bundle.js")
            || (300..<400).contains($0.statusCode) && location.contains("login")) } ?? false
        let tls = (error as NSError?)?.domain == NSURLErrorDomain && [NSURLErrorServerCertificateUntrusted, NSURLErrorServerCertificateHasBadDate,
            NSURLErrorServerCertificateNotYetValid, NSURLErrorServerCertificateHasUnknownRoot, NSURLErrorSecureConnectionFailed].contains((error as NSError?)?.code ?? 0)
        let result: ProbeResult = family ? .family : tls ? .tls : http != nil ? .notFamily : .unreachable
        DispatchQueue.main.async { done(result) }
        session.finishTasksAndInvalidate()
    }.resume()
}

// 后台安装/更新/卸载：只在家长明确点击后运行包内 backend.py，结果是一行 JSON，给家长看的文字由它提供（不含路径或命令）。
// 测试模式只把测试声明的虚构目录和端口交给它；正常使用从不带测试参数。技术细节只写进本入口自己的 Support 目录。
struct BackendReply {
    let ok: Bool
    let state: String
    let message: String
    let origin: String
    let raw: [String: Any]
}

let testProfile: String? = smoke ? environment["FAMILY_DESKTOP_TEST_PROFILE"].flatMap { $0.isEmpty ? nil : $0 } : nil

func backendAvailable() -> Bool {
    guard let res = Bundle.main.resourceURL else { return false }
    return FileManager.default.isExecutableFile(atPath: res.appendingPathComponent("runtime/bin/python3.11").path)
        && FileManager.default.fileExists(atPath: res.appendingPathComponent("app/packaging/macos/backend.py").path)
        && (!smoke || (testProfile != nil && testOrigin != nil))
}

func runBackend(_ command: String, fault: String? = nil, _ done: @escaping @MainActor (BackendReply) -> Void) {
    let failed = BackendReply(ok: false, state: "unavailable", message: "后台操作没有完成，未改动家庭资料；请稍后再试。", origin: "", raw: [:])
    guard backendAvailable(), let res = Bundle.main.resourceURL else { DispatchQueue.main.async { done(failed) }; return }
    var arguments = ["-I", "-B", res.appendingPathComponent("app/packaging/macos/backend.py").path, command,
                     "--resources", res.path, "--support", supportDirectory().path]
    if smoke, let profile = testProfile, let origin = testOrigin {
        arguments += ["--test-profile", profile, "--port", String(origin.port)]
        if let fault { arguments += ["--test-fault", fault] }
    }
    let process = Process()
    process.executableURL = res.appendingPathComponent("runtime/bin/python3.11")
    process.arguments = arguments
    process.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": NSHomeDirectory(), "LANG": "en_US.UTF-8", "TMPDIR": NSTemporaryDirectory()]
    process.standardInput = FileHandle.nullDevice
    let output = Pipe()
    process.standardOutput = output
    try? preparePrivateSupport()
    let logPath = supportDirectory().appendingPathComponent("backend.log").path
    let size = (try? FileManager.default.attributesOfItem(atPath: logPath)[.size] as? Int) ?? nil
    if size == nil || size! > 1_000_000 { FileManager.default.createFile(atPath: logPath, contents: nil, attributes: [.posixPermissions: 0o600]) }
    if let log = FileHandle(forWritingAtPath: logPath) { log.seekToEndOfFile(); process.standardError = log } else { process.standardError = FileHandle.nullDevice }
    DispatchQueue.global(qos: .userInitiated).async {
        var reply = failed
        do {
            try process.run()
            let data = output.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            let line = String(decoding: data, as: UTF8.self).split(separator: "\n").last.map(String.init) ?? ""
            if let object = (try? JSONSerialization.jsonObject(with: Data(line.utf8))) as? [String: Any], let message = object["message"] as? String {
                reply = BackendReply(ok: object["ok"] as? Bool == true, state: object["state"] as? String ?? "", message: message,
                                     origin: object["origin"] as? String ?? "", raw: object)
            }
        } catch {}
        let final = reply
        DispatchQueue.main.async { done(final) }
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, NSMenuItemValidation, WKHTTPCookieStoreObserver {
    var config = DesktopConfig.load()
    var window: NSWindow?
    var webView: WKWebView?
    var statusLabel = NSTextField(wrappingLabelWithString: "")
    var retryButton = NSButton(title: "重试", target: nil, action: nil)
    var changeButton = NSButton(title: "更改地址", target: nil, action: nil)
    var statusView = NSStackView()
    // 首次使用/地址不能用时的最小原生表单：填写或确认本机地址，确认是一起成长网页后才保存并打开原清单。
    var setupView = NSStackView()
    var setupField = NSTextField(string: "")
    var setupMessage = NSTextField(wrappingLabelWithString: "")
    var setupButton = NSButton(title: "连接并打开", target: nil, action: nil)
    var setupBusy = false
    // 全新 Mac 上的“安装后台”：只在只读检查确认没有已有设置、安装、已知服务且端口空闲时显示。
    var installNote = NSTextField(wrappingLabelWithString: "")
    var installButton = NSButton(title: "在这台 Mac 上安装后台", target: nil, action: nil)
    var backendBusy = false
    var backendState = ""
    var backendReplies: [[String: Any]] = []
    var faultPending: String? = smoke ? environment["FAMILY_DESKTOP_TEST_UPDATE_FAULT"].flatMap { $0.isEmpty ? nil : $0 } : nil
    var installScripted = smoke && environment["FAMILY_DESKTOP_TEST_INSTALL"] == "1"
    var popups: [NSWindow] = []
    var loginPending = false      // 工作台发起的登录：同一 origin 的家长登录 cookie 出现后自动回到工作台
    var loginWindow: NSWindow?    // 单独的登录窗口：工作台和打开着的填写框都不动
    var loginWeb: WKWebView?
    var loginBaseline = ""        // 打开登录窗口时已有的登录 cookie；换成新的才算登录完成
    var loginGeneration = 0       // 每个登录窗口自己的一次打开；关掉或换新后，迟到的 cookie 读取不再动它
    var testCookieDelay = 0.0     // 仅 smoke（TestTargets.enabled）：下一次打开登录前一次性的慢读秒数（上限 8），用完即清零
    var testLateIgnored = 0       // 仅 smoke：已被忽略的迟到 cookie 读取次数，供验收确认旧回包真的到达且被拒
    var observingCookies = false
    // 主界面是原生工作台；网页只在家长打开“网页版工具”、原件或照片检查时载入。测试默认沿用原网页验收，声明 native 才验原生工作台。
    var surface = smoke ? (environment["FAMILY_DESKTOP_TEST_SURFACE"] == "native" ? "native" : "web") : "native" { didSet { updateBackBar(); updateMinWidth() } }
    var workspace: WorkspaceStore?
    var workspaceHost: NSHostingController<WorkspaceView>?
    var container: NSView?
    // 网页版工具上方的原生“← 返回清单”条：在网页内容之外，不受网页路由、载入失败或登录页影响；只在从工作台打开网页版时显示。
    let backBar = NSView()
    let backButton = NSButton(title: "", target: nil, action: nil)
    var backBarHeight: NSLayoutConstraint?
    var nativeRan = false
    var attempts = 0
    var mainLoads = 0
    var blocked: [String] = []
    var closeApproved = false
    var quitApproved = false
    var lastQuitReply: Bool?
    var smokeQuitRequests = 0  // read-only test observation; no production branch changes
    var lockHandle: Int32 = -1
    var scriptedInputs: [String] = smoke ? ((try? JSONSerialization.jsonObject(with: Data((environment["FAMILY_DESKTOP_TEST_SETUP_INPUTS"] ?? "[]").utf8))) as? [String] ?? []) : []
    var testEvents: [[String: Any]] = []
    var setupShots = 0
    var testDiscardNext = false  // 测试声明下一次未保存确认选“放弃”；默认仍是“继续编辑”
    var smokeActivity: NSObjectProtocol?
    let retrySeconds = Double(environment["FAMILY_DESKTOP_RETRY_SECONDS"] ?? "") ?? 3
    let maxRetries = Int(environment["FAMILY_DESKTOP_MAX_RETRIES"] ?? "") ?? 10
    let configuration: WKWebViewConfiguration = {
        let c = WKWebViewConfiguration()
        // 正常使用：登录态保存在本用户的应用数据目录；测试：不落盘的独立数据，不碰默认会话。
        c.websiteDataStore = smoke ? .nonPersistent() : .default()
        c.preferences.javaScriptCanOpenWindowsAutomatically = false
        return c
    }()

    func applicationWillFinishLaunching(_ notification: Notification) {
        // 单实例：第二次打开只聚焦锁持有者的窗口，不刷新、不丢草稿。
        try? preparePrivateSupport()
        // 早先写下的设置文件同样收紧为仅本用户可读写。
        if FileManager.default.fileExists(atPath: DesktopConfig.path.path) {
            try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: DesktopConfig.path.path)
        }
        let lockPath = supportDirectory().appendingPathComponent("desktop.lock").path
        lockHandle = open(lockPath, O_CREAT | O_RDWR, 0o600)
        if lockHandle < 0 || flock(lockHandle, LOCK_EX | LOCK_NB) != 0 {
            let holder = (try? String(contentsOfFile: lockPath, encoding: .utf8)).flatMap { Int32($0.trimmingCharacters(in: .whitespacesAndNewlines)) }
            if let holder, holder != getpid() { NSRunningApplication(processIdentifier: holder)?.activate(options: []) }
            emit(["state": "focused_existing_instance"])
            exit(0)
        }
        let pid = "\(getpid())"
        _ = ftruncate(lockHandle, 0)
        _ = pid.withCString { write(lockHandle, $0, strlen($0)) }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        if smoke { smokeActivity = ProcessInfo.processInfo.beginActivity(options: .userInitiated, reason: "虚构验收") }  // 测试期间不被 App Nap 降速
        NSApp.mainMenu = menu()
        installQuietGuards()
        showWindow()
        if !quietNativeTest { NSApp.activate(ignoringOtherApps: true) }
        refreshBackendStatus()
    }

    // 已连接过后台时只读查看：本入口安装的后台有新版本，菜单里才提供“更新后台”；从不自动更新。
    func refreshBackendStatus() {
        guard backendAvailable(), FileManager.default.fileExists(atPath: DesktopConfig.path.path) else { return }
        runBackend("status") { reply in
            self.backendState = reply.state
            if testProfile != nil { emit(["state": "backend_status", "result": reply.state]) }
            if reply.state == "update_available" { self.window?.subtitle = "可以更新后台：菜单“一起成长”→“更新后台到这个版本…”" }
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow(); return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    // 退出（含 Cmd+Q）先按页面原有 beforeunload 判断；有未保存内容时默认继续编辑。后台服务不受影响。
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if smoke { smokeQuitRequests += 1 }
        if backendBusy && !quitApproved {
            if !smoke {
                let alert = NSAlert(); alert.messageText = "后台正在安装或更新"
                alert.informativeText = "请等它完成后再退出，大约一两分钟。"; alert.addButton(withTitle: "好"); alert.runModal()
            }
            return .terminateCancel
        }
        guard !quitApproved, webView != nil || workspace != nil else { return .terminateNow }
        unsavedAny { dirty in
            let reply = !dirty || self.confirmDiscard("退出")
            self.lastQuitReply = reply
            NSApp.reply(toApplicationShouldTerminate: reply)
        }
        return .terminateLater
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard sender === window, !closeApproved, webView != nil || workspace != nil else { return true }
        unsavedAny { dirty in
            if !dirty || self.confirmDiscard("关闭窗口") { self.closeApproved = true; sender.close() }
        }
        return false
    }

    func windowWillClose(_ notification: Notification) {
        guard let closing = notification.object as? NSWindow else { return }
        if closing === window { window = nil; webView = nil; closeApproved = false }
        popups.removeAll { $0 === closing }
        if closing === loginWindow { loginGeneration += 1; loginWeb?.stopLoading(); loginWindow = nil; loginWeb = nil; loginPending = false }
    }

    /// 原生弹出层有未保存输入，或网页版页面自己的 beforeunload 判断有草稿，都算未保存。
    func unsavedAny(_ done: @escaping (Bool) -> Void) {
        if workspace?.hasUnsavedInput == true { return done(true) }
        guard let web = webView, surface == "web" else { return done(false) }
        unsaved(web, done)
    }

    func unsaved(_ web: WKWebView, _ done: @escaping (Bool) -> Void) {
        guard config.policy?.origin.matches(web.url) == true else { return done(false) }
        let js = "(()=>{try{const e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented===true}catch(_){return true}})()"
        web.evaluateJavaScript(js) { value, error in done(error != nil || (value as? Bool) == true) }
    }

    func confirmDiscard(_ action: String) -> Bool {
        if smoke {
            let discard = testDiscardNext; testDiscardNext = false
            testEvents.append(["discard_prompt": action, "choice": discard ? "放弃" : "继续编辑"]); return discard
        }
        let alert = NSAlert()
        alert.messageText = "还有未保存的内容"
        alert.informativeText = "选择“继续编辑”可保留当前输入。放弃只影响这个窗口，后台服务继续运行。"
        alert.addButton(withTitle: "继续编辑")
        alert.addButton(withTitle: "放弃并" + action)
        return alert.runModal() == .alertSecondButtonReturn
    }

    func showWindow() {
        if let window { presentTestWindow(window); return }
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 860),
                         styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        w.title = "一起成长"
        w.minSize = NSSize(width: 360, height: 560)
        // 标题栏和工作台顶栏、网页上方的返回条同一种纸面色（原型 --paper-2），不再是一条白边。
        w.titlebarAppearsTransparent = true
        w.backgroundColor = NSColor(srgbRed: 0xF4 / 255, green: 0xED / 255, blue: 0xDB / 255, alpha: 1)
        w.delegate = self
        w.isReleasedWhenClosed = false
        if !smoke { w.setFrameAutosaveName("FamilyDesktopMain") }
        let web = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.translatesAutoresizingMaskIntoConstraints = false
        let container = NSView()
        buildBackBar()
        container.addSubview(backBar)
        container.addSubview(web)
        statusView.orientation = .vertical
        statusView.alignment = .centerX
        statusView.spacing = 12
        statusView.translatesAutoresizingMaskIntoConstraints = false
        statusLabel.alignment = .center
        statusLabel.preferredMaxLayoutWidth = 320
        retryButton.target = self
        retryButton.action = #selector(retry)
        changeButton.target = self
        changeButton.action = #selector(changeAddress)
        statusView.setViews([statusLabel, retryButton, changeButton], in: .center)
        container.addSubview(statusView)
        let title = NSTextField(labelWithString: "连接本机一起成长服务")
        title.font = .boldSystemFont(ofSize: 17)
        let hint = NSTextField(wrappingLabelWithString: "填写这台 Mac 上一起成长后台的网页地址，或直接使用下面的默认地址。桌面入口不会启动、停止或更改已有后台。")
        hint.preferredMaxLayoutWidth = 300
        setupMessage.preferredMaxLayoutWidth = 300
        setupMessage.textColor = .secondaryLabelColor
        setupField.placeholderString = suggestedOrigin
        setupField.target = self
        setupField.action = #selector(submitSetup)
        setupField.translatesAutoresizingMaskIntoConstraints = false
        setupField.widthAnchor.constraint(equalToConstant: 300).isActive = true
        setupButton.target = self
        setupButton.action = #selector(submitSetup)
        setupButton.keyEquivalent = "\r"
        setupView.orientation = .vertical
        setupView.alignment = .leading
        setupView.spacing = 10
        setupView.translatesAutoresizingMaskIntoConstraints = false
        installNote.preferredMaxLayoutWidth = 300
        installButton.target = self
        installButton.action = #selector(installBackend)
        installNote.isHidden = true
        installButton.isHidden = true
        setupView.setViews([title, hint, setupField, setupButton, setupMessage, installNote, installButton], in: .top)
        setupView.isHidden = true
        container.addSubview(setupView)
        NSLayoutConstraint.activate([
            web.leadingAnchor.constraint(equalTo: container.leadingAnchor), web.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            backBar.leadingAnchor.constraint(equalTo: container.leadingAnchor), backBar.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            backBar.topAnchor.constraint(equalTo: container.topAnchor),
            web.topAnchor.constraint(equalTo: backBar.bottomAnchor), web.bottomAnchor.constraint(equalTo: container.bottomAnchor),
            statusView.centerXAnchor.constraint(equalTo: container.centerXAnchor), statusView.centerYAnchor.constraint(equalTo: container.centerYAnchor),
            statusView.widthAnchor.constraint(lessThanOrEqualTo: container.widthAnchor, constant: -32),
            setupView.centerXAnchor.constraint(equalTo: container.centerXAnchor), setupView.centerYAnchor.constraint(equalTo: container.centerYAnchor),
            setupView.widthAnchor.constraint(lessThanOrEqualTo: container.widthAnchor, constant: -32),
        ])
        w.contentView = container
        self.container = container
        if smoke || w.frame.origin == .zero { w.center() }
        window = w; webView = web
        presentTestWindow(w)
        attempts = 0
        connect()
    }

    func status(_ text: String, retry: Bool) {
        restoreContainer()
        webView?.isHidden = true
        setupView.isHidden = true
        statusView.isHidden = false
        statusLabel.stringValue = text
        retryButton.isHidden = !retry
        changeButton.isHidden = !retry
    }

    @objc func retry() { attempts = 0; config = DesktopConfig.load(); connect() }

    // 页面已打开时先按原有未保存判断：默认“继续编辑”保留原画面、草稿和原地址；明确放弃后才显示地址表单，新地址确认后才重新载入。
    // 首次使用或失败状态下没有可见网页，直接显示表单，不多问。
    @objc func changeAddress() {
        let typed = config.policy?.origin.string ?? config.typed
        guard webView?.isHidden == false || nativeVisible else { attempts = 0; return showSetup("", typed: typed) }
        unsavedAny { dirty in
            guard !dirty || self.confirmDiscard("更改地址") else { return }
            self.attempts = 0
            self.showSetup("", typed: typed)
        }
    }

    func showSetup(_ message: String, typed: String) {
        restoreContainer()
        webView?.isHidden = true
        statusView.isHidden = true
        setupView.isHidden = false
        setupField.stringValue = typed
        setupField.isEnabled = true
        setupButton.isEnabled = true
        setupMessage.stringValue = message
        setupMessage.isHidden = message.isEmpty
        window?.makeFirstResponder(setupField)
        emit(["state": "setup_shown", "typed": typed, "message": message])
        if smoke { setupShots += 1; let name = "setup-\(setupShots)"; Task { await self.snapshot(name) } }
        offerInstall()
        nextScriptedSetup()
    }

    // 没有已保存的连接设置时才做只读检查；确认全新才显示“安装后台”，已有后台或端口被占只说明原因。
    func offerInstall(_ prefix: String = "") {
        installNote.isHidden = true
        installButton.isHidden = true
        guard !backendBusy, backendAvailable(), !FileManager.default.fileExists(atPath: DesktopConfig.path.path) else {
            if installScripted { installScripted = false; finishSmoke() }
            return
        }
        runBackend("check") { reply in
            if testProfile != nil { emit(["state": "backend_check", "result": reply.state, "message": reply.message]) }
            guard !self.setupView.isHidden, !self.backendBusy else { return }
            self.installNote.stringValue = (prefix.isEmpty ? "" : prefix + "\n") + reply.message
            self.installNote.isHidden = reply.state == "unavailable"
            self.installButton.isHidden = reply.state != "fresh"
            self.installButton.isEnabled = true
            guard self.installScripted else { return }
            self.installScripted = false
            if reply.state == "fresh" {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.installButton.performClick(nil) }
            } else {
                Task { await self.snapshot("install-not-offered") }
                self.finishSmoke()
            }
        }
    }

    @objc func installBackend() {
        guard !backendBusy, !installButton.isHidden else { return }
        backendBusy = true
        installButton.isEnabled = false; setupButton.isEnabled = false; setupField.isEnabled = false
        installNote.stringValue = "正在安装后台，通常一两分钟；资料只保存在这台 Mac 上，装好后直接打开清单。"
        emit(["state": "backend_install_started"])
        Task { await self.snapshot("install-running") }
        runBackend("install") { reply in
            self.backendBusy = false
            self.backendReplies.append(reply.raw)
            emit(["state": "backend_install", "ok": reply.ok, "result": reply.state, "message": reply.message])
            self.setupButton.isEnabled = true; self.setupField.isEnabled = true
            guard reply.ok, let origin = ServiceOrigin.parse(reply.origin) else {
                Task { await self.snapshot("install-failed") }
                self.offerInstall(reply.message)
                return self.nextScriptedSetup()
            }
            self.backendState = "current"
            self.setupField.stringValue = origin.string
            self.submitSetup()  // 与“连接并打开”同一确认：确为一起成长网页后才保存地址并打开原清单
        }
    }

    func confirmBackend(_ title: String, _ detail: String, _ action: String) -> Bool {
        if smoke { testEvents.append(["backend_confirm": title]); return true }
        let alert = NSAlert(); alert.messageText = title; alert.informativeText = detail
        alert.addButton(withTitle: action); alert.addButton(withTitle: "取消")
        return alert.runModal() == .alertFirstButtonReturn
    }

    @objc func updateBackend() { backendChange("update") }
    @objc func uninstallBackend() { backendChange("uninstall") }

    // 更新/卸载先按页面原有未保存判断（默认继续编辑），再请家长确认；只处理本入口安装且记录可核对的后台。
    func backendChange(_ command: String) {
        let update = command == "update"
        guard !backendBusy, update ? backendState == "update_available" : ["update_available", "current"].contains(backendState) else { return }
        let go = {
            guard self.confirmBackend(update ? "更新后台到这个版本？" : "卸载后台？",
                                      update ? "更新前会先做完整备份并核对；更新时网页暂停一两分钟。没有完成会自动恢复原版本，资料都保留。"
                                             : "会停止后台并删除程序文件；家庭资料和备份全部保留在这台 Mac 上，不会删除。",
                                      update ? "更新" : "卸载") else { return }
            self.backendBusy = true
            self.status(update ? "正在更新后台，请稍候；完成后自动重新打开。" : "正在卸载后台…", retry: false)
            let fault = update ? self.faultPending : nil
            if update { self.faultPending = nil }
            runBackend(command, fault: fault) { reply in
                self.backendBusy = false
                self.backendReplies.append(reply.raw)
                emit(["state": "backend_" + command, "ok": reply.ok, "result": reply.state, "message": reply.message])
                self.window?.subtitle = reply.message
                if update || !reply.ok {
                    if reply.ok { self.backendState = "current" }
                    self.attempts = 0
                    self.connect()
                } else {
                    self.backendState = reply.state
                    self.status(reply.message, retry: false)
                }
                if !smoke { let alert = NSAlert(); alert.messageText = reply.message; alert.addButton(withTitle: "好"); alert.runModal() }
            }
        }
        if webView?.isHidden == false || nativeVisible {
            unsavedAny { dirty in if !dirty || self.confirmDiscard(update ? "更新后台" : "卸载后台") { go() } }
        } else { go() }
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if item.action == #selector(updateBackend) { return !backendBusy && backendState == "update_available" }
        if item.action == #selector(uninstallBackend) { return !backendBusy && ["update_available", "current"].contains(backendState) }
        // 网页正在载入或载入失败（网页隐藏、显示状态页）时也能回工作台：从工作台打开的网页版始终有回去的路。
        if item.action == #selector(menuWorkbench) { return surface == "web" && config.policy != nil && (webView?.isHidden == false || workspace != nil) }
        if [#selector(menuPrintOriginal), #selector(menuPrintReference)].contains(item.action) { return nativeVisible && workspace?.sheet == nil && workspace?.selected?.task_id.isEmpty == false }
        // 补录只记在已读到的所选孩子这一天；切换孩子、前后一天、重读在读失败时照常可用（已知孩子可切回、可重试）。
        if item.action == #selector(menuOral) { return nativeVisible && workspace?.sheet == nil && workspace?.current != nil }
        if [#selector(menuPrev), #selector(menuNext), #selector(menuToday), #selector(menuChild1), #selector(menuChild2), #selector(menuReload), #selector(menuWebTools)].contains(item.action) {
            return nativeVisible && workspace?.sheet == nil && workspace?.view != nil
        }
        return true
    }

    @objc func submitSetup() {
        guard !setupBusy else { return }
        guard let origin = ServiceOrigin.parse(setupField.stringValue) else {
            setupMessage.stringValue = "地址不正确，未保存。" + DesktopConfig.rule
            setupMessage.isHidden = false
            emit(["state": "setup_rejected", "message": setupMessage.stringValue])
            return nextScriptedSetup()
        }
        setupBusy = true
        setupField.isEnabled = false
        setupButton.isEnabled = false
        setupMessage.stringValue = "正在连接 \(origin.string)…"
        setupMessage.isHidden = false
        probe(origin) { result in
            self.setupBusy = false
            self.setupField.isEnabled = true
            self.setupButton.isEnabled = true
            switch result {
            case .family:
                guard DesktopConfig.save(origin, externalHosts: self.config.externalHosts) else {
                    self.setupMessage.stringValue = "已连上，但没能保存这个地址，请再点一次“连接并打开”。"
                    emit(["state": "setup_save_failed"]); return self.nextScriptedSetup()
                }
                self.config = DesktopConfig.load()
                emit(["state": "setup_saved", "origin": origin.string])
                self.attempts = 0
                return self.connect()
            case .notFamily: self.setupMessage.stringValue = "\(origin.string) 上的服务不是一起成长网页，未保存。请核对端口。"
            case .tls: self.setupMessage.stringValue = "这个地址的证书不受这台 Mac 信任，未保存。桌面入口不会忽略证书错误。"
            case .unreachable: self.setupMessage.stringValue = "连不上 \(origin.string)，未保存。请确认一起成长后台已在运行、端口正确后再试；桌面入口不会自行启动后台或改用其他端口。"
            }
            emit(["state": "setup_probe_failed", "reason": result.rawValue, "message": self.setupMessage.stringValue])
            self.setupShots += 1; let name = "setup-\(self.setupShots)-\(result.rawValue)"
            Task { await self.snapshot(name) }
            self.nextScriptedSetup()
        }
    }

    // 测试模式：把虚构输入逐个填进同一原生输入框并点同一按钮；输入用完仍未连上则结束测试。
    func nextScriptedSetup() {
        guard smoke else { return }
        // 页面已打开后由页面检查负责结束测试；这里只在首用表单阶段输入用完时结束。
        guard !scriptedInputs.isEmpty else { if mainLoads == 0 && !installScripted && !backendBusy { finishSmoke() }; return }
        let text = scriptedInputs.removeFirst()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
            guard !self.setupView.isHidden else { return }
            self.setupField.stringValue = text
            self.setupButton.performClick(nil)
        }
    }

    func failed(_ text: String, _ state: String) {
        status(text, retry: true)
        emit(["state": state, "attempts": attempts, "message": text])
        if smoke && !scriptedInputs.isEmpty {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { self.changeButton.performClick(nil) }
        } else { finishSmoke() }
    }

    func connect() {
        guard let policy = config.policy else {
            emit(["state": "unconfigured"])
            return showSetup(config.problem, typed: config.typed)
        }
        attempts += 1
        status("正在连接本机一起成长服务…", retry: false)
        probe(policy.origin) { self.probed($0, policy: policy) }
    }

    func probed(_ result: ProbeResult, policy: DesktopPolicy) {
        guard let web = webView else { return }
        switch result {
        case .family:
            if surface == "native" { return showWorkspace(policy) }
            status("正在打开…", retry: false)
            web.load(URLRequest(url: policy.origin.url))
        case .tls:
            failed("本机服务的证书不受这台 Mac 信任，未打开。桌面入口不会忽略证书错误。", "tls_untrusted")
        case .notFamily:
            failed("\(policy.origin.string) 上的服务不是一起成长网页，未打开。可点“更改地址”核对端口。", "not_family_service")
        case .unreachable where attempts < maxRetries:
            status("暂时连不上本机一起成长服务（第\(attempts)次）。后台可能尚未启动，稍后自动重试。", retry: true)
            DispatchQueue.main.asyncAfter(deadline: .now() + retrySeconds) { [weak self] in
                guard let self, self.webView === web, self.webView?.isHidden == true, !self.statusView.isHidden, self.attempts > 0 else { return }
                self.connect()
            }
        case .unreachable:
            failed("仍连不上本机一起成长服务，已停止自动重试。桌面入口不会自行启动服务或改用其他端口；请确认后台已运行后点“重试”，或点“更改地址”。", "unavailable")
        }
    }

    // MARK: 导航：只留在原服务同源内；白名单外链交系统浏览器；其余（file/data/javascript/其他程序）一律阻止。
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
        guard let policy = config.policy else { return decisionHandler(.cancel) }
        let url = action.request.url
        if action.shouldPerformDownload { return decisionHandler(policy.download(url) ? .download : .cancel) }
        if action.targetFrame?.isMainFrame == false, let text = url?.absoluteString, text == "about:blank" || text == "about:srcdoc" {
            return decisionHandler(.allow)
        }
        switch policy.navigation(url) {
        case .allow: decisionHandler(.allow)
        case .external:
            decisionHandler(.cancel)
            if action.navigationType == .linkActivated, let url { NSWorkspace.shared.open(url) }
        case .block:
            decisionHandler(.cancel)
            blocked.append(url?.absoluteString ?? "")
            window?.subtitle = "已阻止离开本机服务的链接"
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse, decisionHandler: @escaping @MainActor @Sendable (WKNavigationResponsePolicy) -> Void) {
        guard config.policy?.origin.matches(response.response.url) == true else { return decisionHandler(.cancel) }
        decisionHandler(response.canShowMIMEType ? .allow : .download)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard webView === self.webView else { return }
        statusView.isHidden = true
        setupView.isHidden = true
        webView.isHidden = false
        mainLoads += 1
        if smoke && mainLoads == 1 && environment["FAMILY_DESKTOP_TEST_SURFACE"] != "native" { Task { await self.runSmokeChecks(webView) } }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { loadFailed(webView, error) }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) { loadFailed(webView, error) }

    func loadFailed(_ web: WKWebView, _ error: Error) {
        let code = (error as NSError).code
        if code == NSURLErrorCancelled || (error as NSError).domain == "WebKitErrorDomain" && code == 102 { return }  // 被策略取消/转为下载
        guard web === webView, web.url == nil || web.isHidden else { return }
        attempts = 0
        status("打开本机一起成长服务失败：\(error.localizedDescription)", retry: true)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        status("页面进程意外结束；点“重试”重新打开。未保存的输入可能需要重新填写。", retry: true)
    }

    // MARK: 下载、选文件、弹窗与对话框：沿原网页流程，限定原服务同源。
    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping @MainActor @Sendable (URL?) -> Void) {
        let dir = smoke ? supportDirectory().appendingPathComponent("downloads", isDirectory: true)
                        : FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let name = (suggestedFilename as NSString).lastPathComponent.replacingOccurrences(of: ":", with: "_")
        let base = ((name.isEmpty ? "download" : name) as NSString).deletingPathExtension
        let ext = (name as NSString).pathExtension
        var target = dir.appendingPathComponent(name.isEmpty ? "download" : name)
        var n = 1
        while FileManager.default.fileExists(atPath: target.path) {
            target = dir.appendingPathComponent("\(base) (\(n))" + (ext.isEmpty ? "" : "." + ext)); n += 1
        }
        completionHandler(target)
    }

    func downloadDidFinish(_ download: WKDownload) { window?.subtitle = "已保存到“下载”文件夹"; emit(["state": "download_finished"]) }
    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) { window?.subtitle = "下载未完成：" + error.localizedDescription }

    func sameOrigin(_ origin: WKSecurityOrigin) -> Bool {
        config.policy?.origin.matches(scheme: origin.protocol, host: origin.host, port: origin.port) == true
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor @Sendable ([URL]?) -> Void) {
        guard sameOrigin(frame.securityOrigin) else { return completionHandler(nil) }
        // 测试模式不弹系统面板：只回给受信虚构 origin 一个测试声明的虚构文件，走同一原网页文件输入。
        if smoke {
            let file = environment["FAMILY_DESKTOP_TEST_OPEN_FILE"].map { URL(fileURLWithPath: $0) }
            let ok = file != nil && config.policy?.origin == testOrigin
            testEvents.append(["open_panel": ok ? "test_file" : "cancelled"])
            return completionHandler(ok ? [file!] : nil)
        }
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = false
        panel.canChooseFiles = true
        panel.begin { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    // 录音等媒体只在原服务主页面实际请求时交给系统询问；摄像头等其他类型默认拒绝，不在启动时索权。
    // 测试模式一律拒绝，不触发系统权限询问，用来核对“无权限”时原表单仍可用。
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType, decisionHandler: @escaping @MainActor @Sendable (WKPermissionDecision) -> Void) {
        if smoke { testEvents.append(["media_request": type == .microphone ? "microphone" : "other", "decision": "deny"]); return decisionHandler(.deny) }
        decisionHandler(type == .microphone && frame.isMainFrame && sameOrigin(origin) ? .prompt : .deny)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard let policy = config.policy, let url = action.request.url else { return nil }
        switch policy.navigation(url) {
        case .allow:
            // 同源新窗口（如原件）另开窗口，原页面草稿保留。
            let popup = WKWebView(frame: .zero, configuration: configuration)
            popup.navigationDelegate = self
            popup.uiDelegate = self
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 760), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
            w.isReleasedWhenClosed = false
            w.minSize = NSSize(width: 360, height: 400)
            w.contentView = popup
            w.delegate = self
            w.center()
            presentTestWindow(w)
            popups.append(w)
            return popup
        case .external:
            NSWorkspace.shared.open(url); return nil
        case .block:
            blocked.append(url.absoluteString); window?.subtitle = "已阻止弹出窗口"; return nil
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor @Sendable () -> Void) {
        if smoke { testEvents.append(["alert": message]); return completionHandler() }
        let alert = NSAlert(); alert.messageText = message; alert.addButton(withTitle: "好"); alert.runModal(); completionHandler()
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor @Sendable (Bool) -> Void) {
        // 测试模式按家长保守选择“取消”：页面自己的放弃确认不丢草稿。
        if smoke { testEvents.append(["confirm": message, "choice": false]); return completionHandler(false) }
        let alert = NSAlert(); alert.messageText = message; alert.addButton(withTitle: "确定"); alert.addButton(withTitle: "取消")
        completionHandler(alert.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor @Sendable (String?) -> Void) {
        if smoke { testEvents.append(["prompt": prompt]); return completionHandler(nil) }
        let alert = NSAlert(); alert.messageText = prompt; alert.addButton(withTitle: "确定"); alert.addButton(withTitle: "取消")
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24)); field.stringValue = defaultText ?? ""; alert.accessoryView = field
        completionHandler(alert.runModal() == .alertFirstButtonReturn ? field.stringValue : nil)
    }

    // MARK: 菜单：退出、窗口与编辑快捷键（复制粘贴需要编辑菜单）。
    func menu() -> NSMenu {
        let main = NSMenu()
        func add(_ title: String, _ items: [NSMenuItem]) {
            let item = NSMenuItem(); let sub = NSMenu(title: title); items.forEach(sub.addItem); item.submenu = sub; main.addItem(item)
        }
        add("一起成长", [NSMenuItem(title: "更改本机服务地址…", action: #selector(changeAddress), keyEquivalent: ""),
                     NSMenuItem(title: "更新后台到这个版本…", action: #selector(updateBackend), keyEquivalent: ""),
                     NSMenuItem(title: "卸载后台（保留家庭资料）…", action: #selector(uninstallBackend), keyEquivalent: ""),
                     NSMenuItem.separator(),
                     NSMenuItem(title: "隐藏一起成长", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h"),
                     NSMenuItem.separator(),
                     NSMenuItem(title: "退出桌面入口（后台继续）", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")])
        func command(_ title: String, _ action: Selector, _ key: String) -> NSMenuItem { NSMenuItem(title: title, action: action, keyEquivalent: key) }
        add("清单", [command("补录口头作业…", #selector(menuOral), "n"), NSMenuItem.separator(),
                   command("前一天", #selector(menuPrev), "["), command("后一天", #selector(menuNext), "]"), command("回到今天", #selector(menuToday), "t"),
                   NSMenuItem.separator(), command("第一个孩子", #selector(menuChild1), "1"), command("第二个孩子", #selector(menuChild2), "2"),
                   NSMenuItem.separator(), command("打印原卷…", #selector(menuPrintOriginal), "p"), command("打印家长参考…", #selector(menuPrintReference), "P"),
                   NSMenuItem.separator(), command("刷新清单", #selector(menuReload), "r"), command("网页版工具", #selector(menuWebTools), "e"),
                   command("回到原生工作台", #selector(menuWorkbench), "0")])
        add("编辑", [NSMenuItem(title: "撤销", action: Selector(("undo:")), keyEquivalent: "z"),
                   NSMenuItem(title: "重做", action: Selector(("redo:")), keyEquivalent: "Z"), NSMenuItem.separator(),
                   NSMenuItem(title: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x"),
                   NSMenuItem(title: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c"),
                   NSMenuItem(title: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v"),
                   NSMenuItem(title: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")])
        add("窗口", [NSMenuItem(title: "最小化", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m"),
                   NSMenuItem(title: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")])
        return main
    }

    // MARK: --smoke-test（仅虚构本地服务验收）：真实 WebKit 窗口读取版面，执行测试声明的原网页操作，并尝试被禁止的导航。
    func finishSmoke() {
        guard smoke else { return }
        let hold = Double(environment["FAMILY_DESKTOP_SMOKE_HOLD"] ?? "") ?? 0
        DispatchQueue.main.asyncAfter(deadline: .now() + hold) {
            // 实测：步骤结束时若还开着弹出层，这里的 NSApp.terminate 不会结束进程（qa-cand1、qa-r2tests 各等满 300 秒）。
            // 如实记下退出时还开着哪个弹出层；测试结束（含中途失败）已批准退出，先像“取消”一样收起再退出——步骤失败照旧由各步回执记录。
            let open = self.workspace?.sheet?.id ?? ""
            emit(["state": "exiting", "main_frame_loads": self.mainLoads, "sheet_open": open])
            self.quitApproved = true
            if !open.isEmpty { self.workspace?.sheetDirty = false; self.workspace?.sheet = nil }
            DispatchQueue.main.asyncAfter(deadline: .now() + (open.isEmpty ? 0 : 1)) { NSApp.terminate(nil) }
        }
    }

    // 测试里每次网页调用都有原生时限：异常或超时如实回执（含窗口是否可见），不再等到整轮总超时才没有结果。
    func page(_ web: WKWebView, _ body: String, timeout: Double = 20) async -> Any? {
        final class Once { var done = false }
        let once = Once()
        return await withCheckedContinuation { (k: CheckedContinuation<Any?, Never>) in
            let finish = { (value: Any?) in if !once.done { once.done = true; k.resume(returning: value) } }
            web.callAsyncJavaScript(body, arguments: [:], in: nil, in: .defaultClient) { result in
                switch result {
                case .success(let value): finish(value)
                case .failure(let error):
                    let e = error as NSError
                    finish(["ok": false, "error": e.userInfo["WKJavaScriptExceptionMessage"] as? String ?? e.localizedDescription])
                }
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + timeout) {
                finish(["ok": false, "error": "timeout", "seconds": timeout, "window_visible": self.window?.occlusionState.contains(.visible) ?? false])
            }
        }
    }

    // 一步原网页操作：先执行一次动作，再由原生一侧有界轮询完成条件，不依赖可能被 WebKit 降速的页面计时器；失败或超时如实回执。
    func runStep(_ web: WKWebView, _ step: [String: Any]) async -> Any {
        let limit = step["timeout"] as? Double ?? 15
        let start = Date()
        let action = await page(web, step["js"] as? String ?? "return {ok:true}", timeout: limit)
        guard let until = step["until"] as? String, (action as? [String: Any])?["ok"] as? Bool != false else { return action ?? NSNull() }
        var last: Any?
        while Date().timeIntervalSince(start) < limit {
            last = await page(web, until, timeout: max(1, limit - Date().timeIntervalSince(start)))
            if (last as? [String: Any])?["ok"] as? Bool == true { return ["ok": true, "action": action ?? NSNull(), "state": last ?? NSNull()] }
            await sleep(0.25)
        }
        return ["ok": false, "error": "timeout", "seconds": limit, "action": action ?? NSNull(), "last": last ?? NSNull(),
                "open_panel_requests": testEvents.filter { $0["open_panel"] != nil }.count,
                "window_visible": window?.occlusionState.contains(.visible) ?? false]
    }

    // 更改地址：页面有草稿时经同一未保存确认；测试声明 discard 时选“放弃”，否则选默认的“继续编辑”。
    func changeAddressAttempt(discard: Bool) async -> [String: Any] {
        let loads = mainLoads, seen = testEvents.count
        testDiscardNext = discard
        changeAddress()
        var shown = false, typed = ""
        for _ in 0..<20 where !shown {
            await sleep(0.1)
            if !setupView.isHidden { shown = true; typed = setupField.stringValue }
        }
        if discard { for _ in 0..<100 where mainLoads == loads { await sleep(0.1) } }
        testDiscardNext = false
        return ["ok": true, "prompt": testEvents.dropFirst(seen).filter { $0["discard_prompt"] != nil }, "setup_shown": shown, "typed": typed,
                "web_visible": webView?.isHidden == false, "saved_origin": DesktopConfig.load().policy?.origin.string ?? "", "main_frame_loads": mainLoads]
    }

    func dirty(_ web: WKWebView) async -> Bool {
        await withCheckedContinuation { (k: CheckedContinuation<Bool, Never>) in unsaved(web) { k.resume(returning: $0) } }
    }

    // 测试截图：网页用 WebKit 自身快照，原生表单用视图缓存；只写进测试声明的目录。
    func snapshot(_ name: String) async {
        guard smoke, let dir = environment["FAMILY_DESKTOP_TEST_SNAPSHOT_DIR"], let window, let view = window.contentView else { return }
        var image: NSImage?
        // 回到工作台后网页视图仍在原容器里且未隐藏：只有当前显示的是网页时才取网页快照，否则取窗口里实际显示的原生内容。
        if let web = webView, !web.isHidden, surface == "web", window.contentView === container { image = try? await web.takeSnapshot(configuration: nil) }
        else if let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) {
            view.cacheDisplay(in: view.bounds, to: rep); let i = NSImage(size: view.bounds.size); i.addRepresentation(rep); image = i
        }
        guard let tiff = image?.tiffRepresentation, let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) else { return }
        try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent(name + ".png"))
        // 另存窗口服务器合成后的本窗口实际画面（含标题栏、材质与系统选中底色），用来核对视图缓存截图是否失真；只取本 App 自己的窗口。
        if let shot = CGWindowListCreateImage(.null, .optionIncludingWindow, CGWindowID(window.windowNumber), [.boundsIgnoreFraming, .bestResolution]),
           let real = NSBitmapImageRep(cgImage: shot).representation(using: .png, properties: [:]) {
            try? real.write(to: URL(fileURLWithPath: dir).appendingPathComponent(name + "-window.png"))
        }
        // 本 App 自己另开、当前可见的原件窗口（不含登录窗口）：同样只按自己的窗口号取合成画面，按打开顺序编号存图，并记下标题与地址。
        var documents: [[String: Any]] = []
        for (index, w) in popups.filter({ $0 !== loginWindow && $0.isVisible }).enumerated() {
            let file = name + "-document-\(index + 1).png"
            guard let shot = CGWindowListCreateImage(.null, .optionIncludingWindow, CGWindowID(w.windowNumber), [.boundsIgnoreFraming, .bestResolution]),
                  let png = NSBitmapImageRep(cgImage: shot).representation(using: .png, properties: [:]) else { continue }
            try? png.write(to: URL(fileURLWithPath: dir).appendingPathComponent(file))
            documents.append(["file": file, "title": w.title, "path": (w.contentView as? WKWebView)?.url?.path ?? ""])
        }
        if !documents.isEmpty, let data = try? JSONSerialization.data(withJSONObject: documents, options: [.prettyPrinted, .sortedKeys]) {
            try? data.write(to: URL(fileURLWithPath: dir).appendingPathComponent(name + "-documents.json"))
        }
    }

    func sleep(_ seconds: Double) async { try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000)) }

    // 测试：经菜单同一路径更新/卸载（确认框自动选执行），等到后台回执；更新后等原页面重新打开。
    func backendStep(_ command: String) async -> [String: Any] {
        for _ in 0..<100 where backendState.isEmpty { await sleep(0.1) }
        let before = backendReplies.count, loads = mainLoads
        backendChange(command)
        for _ in 0..<3000 where backendReplies.count == before { await sleep(0.1) }
        guard backendReplies.count > before, let reply = backendReplies.last else {
            return ["ok": false, "error": "no backend reply", "backend_state": backendState]
        }
        if command == "update" { for _ in 0..<600 where mainLoads == loads { await sleep(0.1) } }
        return ["ok": true, "reply": reply, "main_frame_loads": mainLoads, "reloaded": mainLoads > loads,
                "web_visible": webView?.isHidden == false, "subtitle": window?.subtitle ?? "", "backend_state": backendState]
    }

    // 关窗、Esc、Cmd+Q 实际经过同一窗口/应用委托；测试模式里确认框自动选默认的“继续编辑”。
    func closeAttempts(_ web: WKWebView, _ window: NSWindow) async -> [String: Any] {
        let wasDirty = await dirty(web)
        window.performClose(nil)
        await sleep(1)
        let afterClose = self.window === window && window.isVisible
        window.makeFirstResponder(web)
        if let esc = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0, windowNumber: window.windowNumber,
                                      context: nil, characters: "\u{1b}", charactersIgnoringModifiers: "\u{1b}", isARepeat: false, keyCode: 53) {
            window.sendEvent(esc)
        }
        await sleep(0.6)
        let afterEsc = self.window === window && window.isVisible
        lastQuitReply = nil
        // 像菜单 Cmd+Q 一样从运行循环发起；在主队列任务里直接调用会让 terminateLater 等不到页面回复。
        NSApp.perform(#selector(NSApplication.terminate(_:)), with: nil, afterDelay: 0)
        await sleep(2)
        return ["dirty": wasDirty, "window_open_after_close": afterClose, "window_open_after_esc": afterEsc,
                "quit_reply": lastQuitReply.map { $0 ? "terminate" : "cancelled" } ?? "none", "main_frame_loads": mainLoads]
    }

    func runSmokeChecks(_ web: WKWebView) async {
        guard let window, let origin = config.policy?.origin, origin == testOrigin else {
            emit(["state": "loaded_untrusted_origin"]); return finishSmoke()
        }
        await sleep(1.5)
        let markerBefore = await page(web, "return document.cookie.includes('desktop_test_marker=1') || localStorage.getItem('desktop_test_marker') === '1'")
        _ = await page(web, "document.cookie='desktop_test_marker=1; path=/; max-age=3600'; localStorage.setItem('desktop_test_marker','1'); return true")
        let layout = "return JSON.stringify({href:location.href,width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,child_filters:document.querySelectorAll('[data-child-filter]').length,buttons:[...document.querySelectorAll('button')].filter(b=>b.offsetParent&&!b.disabled).length,all_children:/全部孩子/.test(document.body.innerText)})"
        var widths: [Any] = []
        for width in [360.0, 1440.0] {
            window.setContentSize(NSSize(width: width, height: 860))
            await sleep(0.9)
            if let text = await page(web, layout) as? String, let value = try? JSONSerialization.jsonObject(with: Data(text.utf8)) { widths.append(value) }
        }
        // 测试声明的原网页操作（虚构资料）：[{name,width?,js?,until?,timeout?,required?,native?,discard?}]；js/until 是在隔离脚本世界执行的
        // async 函数体。每步结果立即输出；必需步骤失败就停在这里并保留原因，后面的同源与隔离检查照常进行。
        var steps: [[String: Any]] = []
        if let file = environment["FAMILY_DESKTOP_TEST_STEPS"], let data = FileManager.default.contents(atPath: file),
           let list = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] {
            for step in list {
                let name = step["name"] as? String ?? ""
                emit(["state": "step", "name": name])
                if let width = step["width"] as? Double {
                    window.setContentSize(NSSize(width: width, height: 860)); await sleep(0.9)
                }
                let result: Any
                switch step["native"] as? String ?? "" {
                case "snapshot": await snapshot(name); result = ["ok": true]
                case "close_attempts": result = await closeAttempts(web, window)
                case "change_address": result = await changeAddressAttempt(discard: step["discard"] as? Bool == true)
                case "update_backend": result = await backendStep("update")
                case "uninstall_backend": result = await backendStep("uninstall")
                default: result = await runStep(web, step)
                }
                steps.append(["name": name, "result": result])
                emit(["state": "step_done", "name": name, "result": result])
                if (result as? [String: Any])?["ok"] as? Bool == false, step["required"] as? Bool != false {
                    await snapshot(name + "-failed")  // 失败时的实际画面一并保留
                    emit(["state": "steps_stopped", "after": name]); break
                }
            }
        }
        let attempts = ["file:///etc/hosts", "data:text/html,x", "http://\(origin.host):\(origin.port)@example.invalid/",
                        "http://\(origin.host):\(origin.port + 1)/", "x-apple.systempreferences:com.apple.preference.security"]
        for target in attempts {
            _ = await page(web, "location.href=\(String(reflecting: target)); return true")
            await sleep(0.4)
        }
        let still = await page(web, "return location.origin") as? String
        let fresh = await dirty(web)
        emit(["state": "loaded", "origin": origin.string, "widths": widths, "blocked": blocked, "location_origin_after_attempts": still ?? "",
              "main_frame_loads": mainLoads, "unsaved_after_steps": fresh, "steps": steps, "events": testEvents,
              "isolation": ["data_store_persistent": web.configuration.websiteDataStore.isPersistent, "frame_autosave": window.frameAutosaveName,
                            "marker_seen_at_start": markerBefore ?? NSNull(), "support_is_default": supportDirectory().path == defaultSupportDirectory().path]])
        finishSmoke()
    }
}


// MARK: 原生工作台：SwiftUI 视图由 NSHostingController 挂进原窗口；设置、状态与网页版仍用原 AppKit 容器。
extension AppDelegate {
    var nativeVisible: Bool { surface == "native" && window?.contentViewController is NSHostingController<WorkspaceView> }

    func restoreContainer() {
        defer { updateMinWidth() }
        guard let window, let container, window.contentView !== container else { return }
        let frame = window.frame
        window.contentViewController = nil
        window.toolbar = nil
        window.appearance = nil
        window.contentView = container
        window.setFrame(frame, display: true)
    }

    func showWorkspace(_ policy: DesktopPolicy) {
        guard let window else { return }
        if workspace?.client.origin != policy.origin {
            let client = WorkspaceClient(origin: policy.origin, ephemeral: smoke)
            // 原生请求与网页版工具共用同一个网页数据存储里的家长登录（测试模式是不落盘的临时存储，从不读本机默认 cookie）。
            client.sessionCookies = { [weak self] in await self?.configuration.websiteDataStore.httpCookieStore.allCookies() ?? [] }
            let store = WorkspaceStore(client: client)
            store.openDocument = { [weak self] url, name in self?.openDocument(url, name) }
            store.openWebTools = { [weak self] task, intent in self?.openWebTools(task, intent) }
            store.openTopic = { [weak self] record, child in self?.openRecordTopic(record, child) }
            store.openSchoolInfo = { [weak self] child in self?.openSchoolInfo(child) }
            store.openLogin = { [weak self] in self?.openLogin() }
            store.confirmDiscard = { [weak self] action in self?.confirmDiscard(action) ?? false }
            store.onLoaded = { [weak self] in self?.workspaceLoaded() }
            workspace = store
        }
        guard let store = workspace else { return }
        if !observingCookies { observingCookies = true; configuration.websiteDataStore.httpCookieStore.add(self) }
        surface = "native"
        TestTargets.enabled = smoke && environment["FAMILY_DESKTOP_TEST_SURFACE"] == "native"
        // 左清单和右详情固定并排：从历史保存的小窗口启动、或网页版被缩到手机宽度再回来时，先把窗口放宽到工作台可用宽度
        // （留在屏幕可见范围里），清单不会挤掉详情；孩子、日期和所选事项都在同一个工作台里，不受窗口大小影响。
        var frame = window.frame
        if frame.width < AppDelegate.workbenchMinWidth {
            frame.size.width = AppDelegate.workbenchMinWidth
            if let screen = (window.screen ?? NSScreen.main)?.visibleFrame { frame.origin.x = max(screen.minX, min(frame.origin.x, screen.maxX - frame.width)) }
        }
        if let shown = window.contentViewController as? NSHostingController<WorkspaceView> {
            // 工作台已显示在这个窗口里（例如重新读取）：只把视图换成这份清单，不替换窗口内容控制器——替换后真实点击清单行不再选中。
            shown.rootView = WorkspaceView(store: store)
        } else {
            // 从网页版或状态页回来：装回同一个工作台控制器（只换成这份清单），不另建新控制器。
            let host = workspaceHost ?? NSHostingController(rootView: WorkspaceView(store: store))
            host.rootView = WorkspaceView(store: store)
            host.sizingOptions = []
            workspaceHost = host
            window.contentViewController = host
            window.setFrame(frame, display: true)
        }
        if window.frame != frame { window.setFrame(frame, display: true) }
        updateMinWidth()
        window.toolbarStyle = .unified
        window.appearance = NSAppearance(named: .aqua)  // 工作台配色只设计了浅色
        window.subtitle = ""
        Task { await store.load() }
    }

    /// 网页版工具（日历、学校消息、照片检查、打印确认等原功能）在同一窗口打开；指定作业时打开同一份原作业，并带上意图
    /// （print-original 打印原卷、print-reference 打印家长参考、check 照片检查、original 原消息、history 错题诊断与再试）：
    /// 网页只打开对应的原流程，确认、依据核对和防重复照旧，不会自动打印或保存。
    static let webIntents: Set<String> = ["", "print-original", "print-reference", "check", "original", "history", "topic", "school"]

    /// 知识点与练习：同一道原错题（记录编号、孩子编号）在网页版的专门面板里打开——原题、原答、原作业与原有的知识点诊断/
    /// 新题再试，不进整站历史页去找；网页上方“← 返回清单”/⌘0 回到同一工作台，孩子、日期和所选错题都保留。
    func openRecordTopic(_ record: Int, _ child: String) {
        let id = child.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-_."))) ?? ""
        guard record > 0, !id.isEmpty else { return }
        openWebTools("", "topic", fragment: "wrong=\(record)&child=" + id + "&do=topic")
    }

    /// 学校资料与整理状态：同一个孩子（编号）在网页版原有“成长助手”页打开（#page=agent&child=<编号>）；网页只选这个孩子、显示那页，
    /// 不读取消息、不整理、不调用模型。工作台的孩子、日期、所选事项和窗口原样保留，“← 返回清单”/⌘0 照旧回来。
    func openSchoolInfo(_ child: String) {
        let id = child.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-_."))) ?? ""
        guard !id.isEmpty else { return }
        openWebTools("", "school", fragment: "page=agent&child=" + id)
    }

    func openWebTools(_ task: String, _ intent: String = "", fragment: String? = nil) {
        guard let policy = config.policy, let web = webView, AppDelegate.webIntents.contains(intent) else { return }
        guard workspace?.reviewHold() != true else { return }  // the locked review card and its same-request retry stay in view
        guard workspace?.hasUnsavedInput != true || confirmDiscard("打开网页版") else { return }
        workspace?.sheet = nil; workspace?.sheetDirty = false
        var c = URLComponents(url: policy.origin.url, resolvingAgainstBaseURL: false)!
        if let fragment { c.percentEncodedFragment = fragment } else if !task.isEmpty {
            let id = task.addingPercentEncoding(withAllowedCharacters: .alphanumerics.union(CharacterSet(charactersIn: "-_."))) ?? ""
            c.percentEncodedFragment = "task=" + id + (intent.isEmpty ? "" : "&do=" + intent)
        }
        let target = c.url!
        // 每次从原生进入都整页重新载入，网页按 #task= 重读这一项最新保存的状态；同一页面只差 # 时 WebKit 只做同文档跳转、不会重读。
        // 重新载入前沿网页原有 beforeunload 判断（含知识点面板未提交的作答、保存中或回执不明）：有就先问，不同意就原样显示那页、不丢输入。
        unsaved(web) { [weak self] dirty in
            guard let self, web === self.webView else { return }
            self.surface = "web"
            if dirty && !self.confirmDiscard("重新打开网页版") {
                self.statusView.isHidden = true; self.setupView.isHidden = true; web.isHidden = false
                emit(["state": "web_tools_kept_unsaved", "task": task, "intent": intent]); return
            }
            self.status("正在打开网页版…", retry: false)
            let same = web.url.map { AppDelegate.sameDocument($0, target) } ?? false
            if same, let literal = String(data: (try? JSONSerialization.data(withJSONObject: [target.absoluteString])) ?? Data(), encoding: .utf8) {
                web.evaluateJavaScript("history.replaceState(history.state,'',\(literal)[0]);true") { _, error in
                    if error == nil { web.reload() } else { web.load(URLRequest(url: target)) }
                }
            } else { web.load(URLRequest(url: target)) }
            emit(["state": "web_tools_opened", "task": task, "intent": intent, "reload": same])
        }
    }

    /// 只差 # 片段（或完全相同）的两个网址是同一网页文档。
    static func sameDocument(_ a: URL, _ b: URL) -> Bool {
        func base(_ u: URL) -> String? { var c = URLComponents(url: u, resolvingAgainstBaseURL: false); c?.fragment = nil; return c?.string }
        return base(a) != nil && base(a) == base(b)
    }

    /// 测试开关（TestTargets.enabled）下把打开登录的各阶段时间写进既有事件日志，供定位首次点击未出现 login_opened 的原因；
    /// 只记录，不改变产品行为、不重试、不另开窗口。
    func loginTrace(_ stage: String, _ extra: [String: Any] = [:]) {
        guard TestTargets.enabled else { return }
        emit(["state": "login_trace", "stage": stage, "t": Date().timeIntervalSince1970].merging(extra) { current, _ in current })
    }

    /// 登录用原服务自己的登录页（同一 origin、同一网页数据存储），开在单独的登录窗口：工作台视图不被替换，打开着的填写框、
    /// 草稿、已选附件和提交标识都原样保留。新的家长登录 cookie 出现后关掉登录窗口、重读清单；保存仍由家长自己再点一次。
    func openLogin() {
        loginTrace("open_login_entry", ["policy": config.policy != nil, "window_open": loginWindow != nil])
        guard let policy = config.policy else { return }
        if let open = loginWindow { presentTestWindow(open); return }  // 已有（含正在准备的）登录窗口：只把它带到前面
        // 第一次 await 之前就同步登记这一次登录：唯一的登录窗口和 loginWeb 立即存在，连点只会聚焦它，不会再开一个。
        loginGeneration += 1
        let generation = loginGeneration
        let login = WKWebView(frame: .zero, configuration: configuration)
        login.navigationDelegate = self
        login.uiDelegate = self
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 480, height: 640), styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        w.title = "登录家庭账号"
        w.isReleasedWhenClosed = false
        w.minSize = NSSize(width: 360, height: 420)
        // 读到原有登录 cookie 基线之前先显示等待说明，不载入登录页：登录页只能在基线确定之后提交。
        let waiting = NSTextField(labelWithString: "正在准备登录…")
        waiting.textColor = .secondaryLabelColor
        waiting.translatesAutoresizingMaskIntoConstraints = false
        let holder = NSView()
        holder.addSubview(waiting)
        NSLayoutConstraint.activate([waiting.centerXAnchor.constraint(equalTo: holder.centerXAnchor), waiting.centerYAnchor.constraint(equalTo: holder.centerYAnchor)])
        w.contentView = holder
        w.delegate = self
        w.center()
        presentTestWindow(w)
        loginTrace("login_window_shown", ["visible": w.isVisible, "key": w.isKeyWindow, "generation": generation])
        popups.append(w)
        loginWindow = w; loginWeb = login
        Task { @MainActor in
            loginTrace("cookies_await_start", ["generation": generation])
            if TestTargets.enabled, testCookieDelay > 0 { let pause = testCookieDelay; testCookieDelay = 0; await sleep(pause) }  // 仅 smoke：一次、有上限、让出主线程的慢读
            let baseline = WorkspaceClient.session(await configuration.websiteDataStore.httpCookieStore.allCookies(), for: policy.origin)?.value ?? ""
            loginTrace("cookies_await_end", ["generation": generation])
            // 迟到的读取只属于它自己那一次：窗口已关、已换新或已被接管，就不设基线、不载入、不动新窗口。
            guard generation == loginGeneration, loginWindow === w, loginWeb === login else {
                if TestTargets.enabled { testLateIgnored += 1 }
                loginTrace("cookies_late_ignored", ["generation": generation, "current": loginGeneration]); return
            }
            loginBaseline = baseline
            loginPending = true
            w.contentView = login
            login.load(URLRequest(url: policy.origin.url.appendingPathComponent("login")))
            emit(["state": "login_opened", "window": true])
        }
    }

    nonisolated func cookiesDidChange(in cookieStore: WKHTTPCookieStore) {
        Task { @MainActor in await self.sessionChanged() }
    }

    /// 家长登录状态变了：登录完成就回工作台；工作台开着时重读（退出后服务端会拒绝，工作台显示需要登录）。
    func sessionChanged() async {
        guard let policy = config.policy else { return }
        let current = WorkspaceClient.session(await configuration.websiteDataStore.httpCookieStore.allCookies(), for: policy.origin)
        if loginPending, let current, current.value != loginBaseline {
            loginPending = false
            emit(["state": "login_returned"])
            loginWindow?.close()
            if let window { presentTestWindow(window) }  // 登录窗口关掉后回到工作台（和它打开着的填写框），下一次点击直接生效
            // 工作台一直开着：只重读清单，不换掉工作台视图（换掉会丢掉打开着的填写框）。
            if surface == "native", let store = workspace { await store.load() } else { showWorkspace(policy) }
            return
        }
        if surface == "native", let store = workspace { await store.load() }
    }

    /// 原件等富文档：只开原服务同源地址，另开窗口，工作台与草稿不受影响。
    func openDocument(_ url: URL, _ name: String) {
        guard config.policy?.origin.matches(url) == true else { return }
        let popup = WKWebView(frame: .zero, configuration: configuration)
        popup.navigationDelegate = self
        popup.uiDelegate = self
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 760), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        w.title = name
        w.isReleasedWhenClosed = false
        w.minSize = NSSize(width: 360, height: 400)
        w.contentView = popup
        w.delegate = self
        w.center()
        presentTestWindow(w)
        popups.append(w)
        popup.load(URLRequest(url: url))
        emit(["state": "document_opened"])
    }

    @objc func menuOral() { workspace?.sheetDirty = false; workspace?.sheet = .oral }
    @objc func menuPrev() { workspace?.shift(-1) }
    @objc func menuNext() { workspace?.shift(1) }
    @objc func menuToday() { workspace?.change(day: workspace?.view?.today ?? "") }
    @objc func menuChild1() { workspace?.childAt(0) }
    @objc func menuChild2() { workspace?.childAt(1) }
    @objc func menuReload() { Task { await workspace?.load() } }
    @objc func menuWebTools() { openWebTools("") }
    @objc func menuPrintOriginal() { if let id = workspace?.selected?.task_id, !id.isEmpty { openWebTools(id, "print-original") } }
    @objc func menuPrintReference() { if let id = workspace?.selected?.task_id, !id.isEmpty { openWebTools(id, "print-reference") } }
    @objc func menuWorkbench() {
        guard let policy = config.policy else { return }
        guard let web = webView, surface == "web" else { return showWorkspace(policy) }
        unsaved(web) { dirty in
            if !dirty || self.confirmDiscard("回到工作台") { self.showWorkspace(policy) } else { emit(["state": "workbench_kept_unsaved"]) }
        }
    }

    /// 网页上方的“← 返回清单”：和菜单“回到原生工作台”（⌘0）同一条路——网页自己的未保存判断（草稿、保存中、回执不明）先问，
    /// 默认“继续编辑”留在原页；网页没载入、载入失败或停在别处时没有可判断的同源页面，直接回工作台。不发任何写入；
    /// 孩子、日期和所选事项由同一个工作台保留。
    @objc func backToList() {
        emit(["state": "web_back_clicked", "web_visible": webView?.isHidden == false])
        menuWorkbench()
    }

    /// 返回条只跟“从工作台打开的网页版”：有工作台、有服务地址、当前是网页面（包括网页载入中、载入失败时的状态页）。
    /// 原生工作台是固定并排的左清单（340）和右详情：窄于这个宽度时清单会挤掉详情。网页版仍可缩到手机宽度 360。
    static let workbenchMinWidth: CGFloat = 900

    /// 最小宽度跟着当前显示的面：显示原生工作台时不小于 900；网页版（含载入中、失败时的状态页）仍是 360。
    /// 更换窗口内容（工作台控制器、网页容器）后系统会重设记下的最小尺寸，所以每次换完再设一次；拖动时另由 windowWillResize 把关。
    func updateMinWidth() {
        guard let window else { return }
        let width: CGFloat = surface == "native" && workspace != nil ? AppDelegate.workbenchMinWidth : 360
        window.minSize = NSSize(width: width, height: 560)
        window.contentMinSize = NSSize(width: width, height: 500)
    }

    /// 家长拖动窗口边缘时：显示原生工作台就不窄于可用宽度；网页版照常可缩到 360。
    func windowWillResize(_ sender: NSWindow, to frameSize: NSSize) -> NSSize {
        guard sender === window, surface == "native", sender.contentViewController is NSHostingController<WorkspaceView> else { return frameSize }
        return NSSize(width: max(frameSize.width, AppDelegate.workbenchMinWidth), height: frameSize.height)
    }

    func updateBackBar() {
        let show = surface == "web" && workspace != nil && config.policy != nil
        backBar.isHidden = !show
        backBarHeight?.constant = show ? 60 : 0
    }

    func buildBackBar() {
        func rgb(_ hex: Int) -> NSColor { NSColor(srgbRed: CGFloat(hex >> 16 & 0xFF) / 255, green: CGFloat(hex >> 8 & 0xFF) / 255, blue: CGFloat(hex & 0xFF) / 255, alpha: 1) }
        let rounded = NSFont.systemFont(ofSize: 15, weight: .semibold)
        backBar.wantsLayer = true
        backBar.layer?.backgroundColor = rgb(0xF4EDDB).cgColor
        backBar.translatesAutoresizingMaskIntoConstraints = false
        backButton.target = self
        backButton.action = #selector(backToList)
        backButton.isBordered = false
        backButton.wantsLayer = true
        backButton.layer?.cornerRadius = 22
        backButton.layer?.backgroundColor = rgb(0xE3F1D0).cgColor
        backButton.layer?.borderWidth = 1.5
        backButton.layer?.borderColor = rgb(0x86BE59).cgColor
        backButton.attributedTitle = NSAttributedString(string: "←  返回清单", attributes: [
            .font: NSFont(descriptor: rounded.fontDescriptor.withDesign(.rounded) ?? rounded.fontDescriptor, size: 15) ?? rounded, .foregroundColor: rgb(0x1F4A1C)])
        backButton.setAccessibilityIdentifier("web-back")
        backButton.setAccessibilityLabel("返回清单")
        backButton.toolTip = "回到原生每日清单（⌘0）；网页里有未保存的内容会先问"
        backButton.translatesAutoresizingMaskIntoConstraints = false
        let note = NSTextField(labelWithString: "网页版工具 · 回清单后孩子、日期和所选事项不变")
        note.font = .systemFont(ofSize: 13)
        note.textColor = rgb(0x665A48)
        note.lineBreakMode = .byTruncatingTail
        note.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        note.translatesAutoresizingMaskIntoConstraints = false
        let rule = NSView()
        rule.wantsLayer = true
        rule.layer?.backgroundColor = rgb(0xE7DDC8).cgColor
        rule.translatesAutoresizingMaskIntoConstraints = false
        [backButton, note, rule].forEach(backBar.addSubview)
        if smoke {
            // 测试定位：和工作台控件一样登记一个不接收点击的锚点（hitTest 为 nil），测试在它的位置投递真实鼠标事件，由按钮自己处理。
            let anchor = ProbeAnchor()
            anchor.translatesAutoresizingMaskIntoConstraints = false
            backButton.addSubview(anchor)
            NSLayoutConstraint.activate([anchor.leadingAnchor.constraint(equalTo: backButton.leadingAnchor), anchor.trailingAnchor.constraint(equalTo: backButton.trailingAnchor),
                                         anchor.topAnchor.constraint(equalTo: backButton.topAnchor), anchor.bottomAnchor.constraint(equalTo: backButton.bottomAnchor)])
            TestTargets.register(anchor, "web-back", "返回清单")
        }
        let height = backBar.heightAnchor.constraint(equalToConstant: 0)
        backBarHeight = height
        NSLayoutConstraint.activate([
            height,
            backButton.leadingAnchor.constraint(equalTo: backBar.leadingAnchor, constant: 16), backButton.centerYAnchor.constraint(equalTo: backBar.centerYAnchor),
            backButton.heightAnchor.constraint(equalToConstant: 44), backButton.widthAnchor.constraint(greaterThanOrEqualToConstant: 136),
            note.leadingAnchor.constraint(equalTo: backButton.trailingAnchor, constant: 14), note.centerYAnchor.constraint(equalTo: backBar.centerYAnchor),
            note.trailingAnchor.constraint(lessThanOrEqualTo: backBar.trailingAnchor, constant: -16),
            rule.leadingAnchor.constraint(equalTo: backBar.leadingAnchor), rule.trailingAnchor.constraint(equalTo: backBar.trailingAnchor),
            rule.bottomAnchor.constraint(equalTo: backBar.bottomAnchor), rule.heightAnchor.constraint(equalToConstant: 1),
        ])
        backBar.isHidden = true
    }

    func workspaceLoaded() {
        guard smoke, surface == "native", !nativeRan, workspace?.view != nil || workspace?.error.isEmpty == false else { return }
        nativeRan = true
        Task { await runNativeChecks() }
    }

    // MARK: 原生验收（仅 --smoke-test + 虚构后台）：经无障碍树找控件，在其位置投递真实鼠标/键盘事件，读回控件文字；截图只取本窗口。
    struct AXNode { let id: String; let text: String; let frame: NSRect; var role = "" }

    func axNodes(_ root: NSObject, _ out: inout [AXNode], _ depth: Int = 0) {
        guard depth < 80, out.count < 4000 else { return }
        func string(_ key: String) -> String {
            guard root.responds(to: NSSelectorFromString(key)) else { return "" }
            let v = root.value(forKey: key)
            return (v as? String) ?? (v as? NSAttributedString)?.string ?? (v.map { "\($0)" } ?? "")
        }
        let id = string("accessibilityIdentifier")
        let text = [string("accessibilityLabel"), string("accessibilityTitle"), string("accessibilityValue")].filter { !$0.isEmpty }.joined(separator: " ")
        var frame = NSRect.zero
        if root.responds(to: NSSelectorFromString("accessibilityFrame")), let v = root.value(forKey: "accessibilityFrame") as? NSValue { frame = v.rectValue }
        let role = root.responds(to: NSSelectorFromString("accessibilityRole")) ? (root.value(forKey: "accessibilityRole") as? String ?? "") : ""
        out.append(AXNode(id: id, text: text, frame: frame, role: role))
        guard root.responds(to: NSSelectorFromString("accessibilityChildren")), let children = root.value(forKey: "accessibilityChildren") as? [Any] else { return }
        for child in children { if let o = child as? NSObject { axNodes(o, &out, depth + 1) } }
    }

    func testWindows() -> [NSWindow] { [window?.attachedSheet, window].compactMap { $0 } }

    func nodes() -> [AXNode] {
        var out: [AXNode] = []
        for w in testWindows() { axNodes(w, &out) }
        return out
    }

    /// 先找无障碍树；SwiftUI 没有在进程内提供节点时，用工作台登记的控件位置（换算成屏幕坐标）与其显示文字。
    func find(_ id: String, contains: String = "") -> AXNode? {
        if let node = nodes().first(where: { $0.id == id && (contains.isEmpty || $0.text.contains(contains)) && $0.frame.width > 0 }) { return node }
        guard let (view, text) = TestTargets.live(id), contains.isEmpty || text.contains(contains), let w = view.window else { return nil }
        let frame = w.convertToScreen(view.convert(view.bounds, to: nil))
        return frame.width > 0 ? AXNode(id: id, text: text, frame: frame) : nil
    }

    /// 控件不在可见区域时，像滚轮一样让它所在的真实滚动视图滚到那里（不调用工作台自己的任何动作）。
    func reveal(_ id: String) async -> Bool {
        // “即将”是清单最后一行、唯一稳定的 upcoming 锚点：同样可能还没建出来，按同一条公开逐行显露路径找，其他标识不放开。
        if TestTargets.live(id) == nil, id.hasPrefix("row-") || id.hasPrefix("wrong-") || id == "upcoming" { return await revealUnbuiltRow(id) }
        guard let (view, _) = TestTargets.live(id), !onScreen(view) else { return false }
        var moved = view.scrollToVisible(view.bounds)
        if !moved, let scroll = view.enclosingScrollView, let doc = scroll.documentView {
            // 真实滚动视图自己的滚动：把控件移到可见区域中间。
            let target = doc.convert(view.bounds, from: view), page = scroll.contentView.bounds
            scroll.contentView.scroll(to: NSPoint(x: page.origin.x, y: max(0, min(target.midY - page.height / 2, doc.bounds.height - page.height))))
            scroll.reflectScrolledClipView(scroll.contentView); moved = true
        }
        if moved { await sleep(0.5) }
        return moved
    }

    /// 系统列表只为可见区附近的行建视图：要点的行在下面还没建出来时，像家长往下翻一样用表格公开的“显露这一行”逐行往下
    /// （以表格行数为上限），直到这一行真的建进列表；不调用工作台的选择、不改选中，之后仍是真实点击。
    func revealUnbuiltRow(_ id: String) async -> Bool {
        for table in testWindows().flatMap({ tables(in: $0.contentView) }) {
            for index in 0..<min(table.numberOfRows, 200) {
                table.scrollRowToVisible(index); await sleep(0.12)
                if TestTargets.live(id) != nil { await sleep(0.3); return true }
            }
        }
        return false
    }

    /// find_text 要找的文字在还没建出来的行里时（系统列表只为可见区附近建行）：同上用表格公开的“显露这一行”逐行往下（以表格行数、
    /// 最多 200 行为限），每翻一行只认这时真正建出并显示在窗口里的控件文字，或中心在测试窗口内的无障碍文字；翻到就停。
    /// 不读清单数据、不选择、不点击；翻遍仍看不到就如实返回空。
    func revealUnbuiltText(_ text: String) async -> [String] {
        func seen() -> [String] {
            let built = TestTargets.anchors.keys.sorted().filter { id in
                guard let (view, words) = TestTargets.live(id) else { return false }
                return words.contains(text) && onScreen(view)
            }
            let windows = testWindows().map(\.frame)
            let ax = nodes().filter { node in
                node.text.contains(text) && node.frame.width > 0 && windows.contains { $0.contains(NSPoint(x: node.frame.midX, y: node.frame.midY)) }
            }
            return built + ax.map { $0.id.isEmpty ? "(ax)" : $0.id }
        }
        for table in testWindows().flatMap({ tables(in: $0.contentView) }) {
            for index in 0..<min(table.numberOfRows, 200) {
                table.scrollRowToVisible(index); await sleep(0.12)
                let hits = seen()
                if !hits.isEmpty { await sleep(0.3); return hits }
            }
        }
        return []
    }

    /// 探针范围内恰有一个系统弹出菜单或日期控件时，它在屏幕上的位置；没有或不止一个就返回 nil（照旧点探针中心）。
    /// SwiftUI 的菜单式 Picker 不一定是 AppKit 弹出按钮：同时认无障碍树里角色为弹出按钮/日期字段/菜单按钮的元素（同一控件只算一次）。
    func soleControl(in frame: NSRect) -> NSRect? {
        var found: [NSRect] = []
        let roles: Set<String> = ["AXPopUpButton", "AXDateField", "AXMenuButton"]
        // SwiftUI 的控件可能在比常规节点更深处：只为这一查找按角色往下多找几层（有层数与节点数上限）。
        var budget = 6000
        func deep(_ object: NSObject, _ depth: Int) {
            budget -= 1
            guard budget > 0, depth < 60 else { return }
            let role = object.responds(to: NSSelectorFromString("accessibilityRole")) ? (object.value(forKey: "accessibilityRole") as? String ?? "") : ""
            if roles.contains(role), object.responds(to: NSSelectorFromString("accessibilityFrame")), let v = object.value(forKey: "accessibilityFrame") as? NSValue {
                let r = v.rectValue
                if r.width > 0, frame.contains(NSPoint(x: r.midX, y: r.midY)) { found.append(r) }
            }
            guard object.responds(to: NSSelectorFromString("accessibilityChildren")), let children = object.value(forKey: "accessibilityChildren") as? [Any] else { return }
            for child in children { if let o = child as? NSObject { deep(o, depth + 1) } }
        }
        testWindows().forEach { deep($0, 0) }
        func walk(_ view: NSView) {
            if view.isHidden { return }
            if view is NSPopUpButton || view is NSDatePicker, let w = view.window {
                let r = w.convertToScreen(view.convert(view.bounds, to: nil))
                if r.width > 0, frame.contains(NSPoint(x: r.midX, y: r.midY)) { found.append(r) }
            }
            view.subviews.forEach(walk)
        }
        testWindows().compactMap(\.contentView).forEach(walk)
        var unique: [NSRect] = []
        for r in found where !unique.contains(where: { abs($0.midX - r.midX) < 4 && abs($0.midY - r.midY) < 4 }) { unique.append(r) }
        return unique.count == 1 ? unique[0] : nil
    }

    /// 探针整行里真实可点的控件位置：沿行的水平中线从右往左（表单行的控件在右侧）对窗口做真实命中测试，取第一个命中按钮、
    /// 弹出菜单或日期控件（不是容器、不是文字框）的点；同时记下每个采样点命中的类名供核对。只找位置，不设值、不调用动作。
    func controlPoint(in frame: NSRect) -> (point: NSPoint?, hits: [String]) {
        var hits: [String] = []
        for step in stride(from: 19, through: 1, by: -1) {
            let point = NSPoint(x: frame.minX + frame.width * CGFloat(step) / 20, y: frame.midY)
            guard let w = testWindows().first(where: { $0.frame.contains(point) }), let content = w.contentView else { continue }
            let local = w.convertFromScreen(NSRect(origin: point, size: .zero)).origin
            guard let hit = (content.superview ?? content).hitTest(local) else { continue }
            let name = String(describing: type(of: hit)); hits.append(name)
            let control = hit is NSPopUpButton || hit is NSDatePicker || name.contains("PopUp") || name.contains("DatePicker")
                || name.contains("Button") || (hit is NSControl && !(hit is NSTextField))
            if control { return (point, hits) }
        }
        return (nil, hits)
    }

    func tables(in view: NSView?) -> [NSTableView] {
        guard let view, !view.isHidden else { return [] }
        if let table = view as? NSTableView { return [table] }
        return view.subviews.flatMap { tables(in: $0) }
    }

    /// 控件中心在它所在滚动视图的可见区域内，也在窗口内容里。
    func onScreen(_ view: NSView) -> Bool {
        guard let w = view.window, w.isVisible, let content = w.contentView else { return false }
        let rect = content.convert(view.bounds, from: view), center = NSPoint(x: rect.midX, y: rect.midY)
        let seen = view.enclosingScrollView.map { content.convert($0.contentView.bounds, from: $0.contentView) } ?? content.bounds
        return seen.contains(center) && content.bounds.contains(center)
    }

    /// 只认真正显示在窗口里的文字：登记了显示文字的控件可见（必要时先滚过去）；不读清单数据本身。
    func shown(_ text: String) async -> [String] {
        var ids: [String] = []
        for id in TestTargets.anchors.keys.sorted() where (TestTargets.live(id)?.1 ?? "").contains(text) {
            _ = await reveal(id)
            if let (view, _) = TestTargets.live(id), onScreen(view) { ids.append(id) }
        }
        return ids
    }

    func post(_ type: NSEvent.EventType, at screen: NSPoint, in w: NSWindow, clickCount: Int = 1) {
        let p = w.convertFromScreen(NSRect(origin: screen, size: .zero)).origin
        if let e = NSEvent.mouseEvent(with: type, location: p, modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: w.windowNumber,
                                      context: nil, eventNumber: 0, clickCount: clickCount, pressure: type == .leftMouseDown ? 1 : 0) { deliverTestEvent(e) }
    }

    /// clickCount（仅smoke测试步骤 click_count）：1 = 原来的单击；2 = 同一已核对位置的真实双击（第二对按下/抬起带 clickCount 2）。
    /// 仅测试：安静模式下窗口透明、可能不在屏幕上，列表的虚拟化行未必已真正布局/绘制。取位置与投递事件前，先对本测试窗口
    /// 强制布局与绘制（与家长可见窗口自然会做的一样），再按真实可达位置操作。只做渲染准备，不改业务或输入绑定。
    func prepareTestRender() {
        for w in testWindows() {
            guard let v = w.contentView else { continue }
            v.layoutSubtreeIfNeeded(); w.displayIfNeeded()
            if let rep = v.bitmapImageRepForCachingDisplay(in: v.bounds) { v.cacheDisplay(in: v.bounds, to: rep) }
        }
    }

    func click(_ id: String, contains: String = "", fraction: [Double]? = nil, clickCount: Int = 1) async -> [String: Any] {
        prepareTestRender()
        guard clickCount == 1 || clickCount == 2 else { return ["ok": false, "error": "invalid click_count", "id": id, "click_count": clickCount] }
        let unbuilt = TestTargets.live(id) == nil, scrolled = await reveal(id)
        guard let node = find(id, contains: contains) else { return ["ok": false, "error": "control not found", "id": id, "unbuilt_row": unbuilt] }
        var center = NSPoint(x: node.frame.midX, y: node.frame.midY), row = -1
        var rowTable: NSTableView?
        // 列表里的一行：用表格自己的那一行（锚点所在的那一行）的位置；先让表格自己滚到这一行，再点这一行的中间。
        var geometry: [String: Any] = [:]
        if let (anchor, _) = TestTargets.live(id), let (table, index) = TestTargets.row(of: anchor), let tw = table.window {
            // 用表格公开的显露行操作；不直接改 clip-view 偏移去强行居中。
            // 行内控件（非 row- 整行）已整块在表格可见区内时不再滚整行：e2b 实测这一步把已可见的开始时间框整体移动 45pt
            // （探针屏幕 y90，点击处对应 y135）；整行目标或控件未完全可见时照旧滚，随后都按控件滚动后的真实位置点击。
            let before = anchor.convert(anchor.bounds, to: table), visibleBefore = table.visibleRect
            let shown = !id.hasPrefix("row-") && visibleBefore.contains(before)
            if !shown { table.scrollRowToVisible(index) }
            await sleep(0.4); row = index; rowTable = table
            geometry = ["row_scrolled": !shown, "target_in_table_before": NSStringFromRect(before), "table_visible_before": NSStringFromRect(visibleBefore),
                        "target_in_table_after": NSStringFromRect(anchor.convert(anchor.bounds, to: table)), "table_visible_after": NSStringFromRect(table.visibleRect),
                        "row_rect": NSStringFromRect(table.rect(ofRow: index))]
            // Click the current control's own frame, not the arbitrary centre of its layout row.
            // The row can include empty padding beside a short SwiftUI label. The selected original ID below is still mandatory.
            let r = tw.convertToScreen(anchor.convert(anchor.bounds, to: nil)); center = NSPoint(x: r.midX, y: r.midY)
        }
        // 带标签的复合控件（Picker、DatePicker 整行）：探针框住整行时点在容器空白处打不开控件。探针范围内恰有一个系统弹出/日期控件时，
        // 改点那个控件自己的中心——仍是真实鼠标事件，不设值、不调用动作；其他控件和列表行照旧。
        var redirected = false, sampled: [String] = [], explicit: NSPoint?
        if let fraction {
            // 步骤明确给出的探针内归一化点（x 从左、y 从上，各在 0…1，按截图上可见控件的位置）：就点这里，不再自动改走。
            guard fraction.count == 2, fraction.allSatisfy({ $0.isFinite && $0 >= 0 && $0 <= 1 }), node.frame.width > 0, node.frame.height > 0 else {
                return ["ok": false, "error": "invalid fraction", "id": id, "fraction": fraction]
            }
            let point = NSPoint(x: node.frame.minX + node.frame.width * CGFloat(fraction[0]), y: node.frame.maxY - node.frame.height * CGFloat(fraction[1]))
            explicit = point; center = point
        } else if rowTable == nil, let real = soleControl(in: node.frame) { center = NSPoint(x: real.midX, y: real.midY); redirected = true }
        else if rowTable == nil, id.hasPrefix("oral-") || id.hasPrefix("feedback-") || id.hasPrefix("wrong-add") {
            // 只作诊断、不改点击位置：实测 SwiftUI 菜单式 Picker 整行命中同一个 PlatformGroupContainer，按命中找不到单独的控件点。
            sampled = controlPoint(in: node.frame).hits
        }
        // 诊断：探针范围里能看到的可交互角色（只记录，供核对命中，不参与选择）。
        let probeRoles = nodes().filter { !$0.role.isEmpty && $0.frame.width > 0 && node.frame.contains(NSPoint(x: $0.frame.midX, y: $0.frame.midY)) }.map(\.role)
        guard let w = testWindows().first(where: { $0.frame.contains(center) }) else { return ["ok": false, "error": "control outside the test window", "id": id, "scrolled": scrolled, "has_scroll_view": TestTargets.live(id)?.0.enclosingScrollView != nil] }
        // 像家长先把窗口点到最前面：App 不在前台、窗口不是当前窗口时先激活（只激活，不算这一步的点击）。
        var activated = false
        if !w.isKeyWindow {
            if quietNativeTest { w.makeKey() }  // 不激活 App：只在本 App 内设为键盘窗口
            else { NSApp.activate(ignoringOtherApps: true); w.makeKeyAndOrderFront(nil); await sleep(0.5); activated = true }
        }
        let local = w.convertFromScreen(NSRect(origin: center, size: .zero)).origin
        // NSView.hitTest 接收父视图坐标；这里只修正测试定位，不修改控件选择。
        let hit = w.contentView?.hitTest(w.contentView?.superview?.convert(local, from: nil) ?? local)
        // 只读诊断：命中的真实控件是否可用/可编辑/肯接焦点、是否仍连在本窗口与本行，以及点击前的焦点；不设焦点、不改值。
        var hitState: [String: Any] = ["first_responder_before": w.firstResponder.map { String(describing: type(of: $0)) } ?? "none"]
        if let h = hit {
            hitState["hit_accepts_first_responder"] = h.acceptsFirstResponder; hitState["hit_in_window"] = h.window === w; hitState["hit_hidden"] = h.isHiddenOrHasHiddenAncestor
            if let c = h as? NSControl { hitState["hit_enabled"] = c.isEnabled; hitState["hit_refuses_first_responder"] = c.refusesFirstResponder }
            if let f = h as? NSTextField { hitState["hit_editable"] = f.isEditable; hitState["hit_selectable"] = f.isSelectable }
            if let t = rowTable { hitState["hit_row"] = t.row(for: h) }
        }
        // 测试定位：新版 SwiftUI 会由表格本身接收行内点击。核真实行坐标和随后读回的选中项，不能仅凭命中视图类型拒绝它。
        // 空白处、科目标题、另一窗口仍拒绝；下面只投递鼠标事件，不直接设置选择。
        let atRow = rowTable.map { $0.row(at: $0.convert(local, from: nil)) } ?? -1
        if id.hasPrefix("row-"), row < 0 || atRow != row || rowTable?.window !== w || hit.map({ String(describing: type(of: $0)).contains("HeaderForSection") }) == true {
            let correctedHit = w.contentView?.hitTest(w.contentView?.superview?.convert(local, from: nil) ?? local)
            var chain: [String] = [], next = hit
            while let v = next, chain.count < 12 { chain.append("\(String(describing: type(of: v))) frame=\(v.frame) bounds=\(v.bounds)"); next = v.superview }
            return ["ok": false, "error": "not on this list row", "id": id, "row": row, "point_row": atRow, "hit": hit.map { String(describing: type(of: $0)) } ?? "none",
                    "corrected_hit": correctedHit.map { String(describing: type(of: $0)) } ?? "none", "hit_chain": chain,
                    "table_bounds": rowTable.map { NSStringFromRect($0.bounds) } ?? "", "table_visible": rowTable.map { NSStringFromRect($0.visibleRect) } ?? "",
                    "row_rect": rowTable.map { NSStringFromRect($0.rect(ofRow: row)) } ?? "", "click_screen": NSStringFromPoint(center), "click_window": NSStringFromPoint(local),
                    "app_active": NSApp.isActive, "key": w.isKeyWindow, "app_key_window": NSApp.keyWindow?.windowNumber ?? -1, "window_number": w.windowNumber,
                    "window_can_key": w.canBecomeKey, "window_visible": w.isVisible, "window_sheet": w.attachedSheet?.windowNumber ?? -1]
        }
        // 行内控件的锚点必须真的被命中：点落在列表本身（不在任何行上）说明行未就位或锚点已失效，不能当作点击成功。
        if !id.hasPrefix("row-"), let (anchor, _) = TestTargets.live(id), let (table, anchorRow) = TestTargets.row(of: anchor), hit is NSTableView {
            return ["ok": false, "error": "in-row control not hit: the point lands on the list itself", "id": id, "anchor_row": anchorRow,
                    "point_row": table.row(at: table.convert(local, from: nil)), "hit": hit.map { String(describing: type(of: $0)) } ?? "none",
                    "anchor_reachable": TestTargets.reachable(anchor), "click_screen": NSStringFromPoint(center),
                    "row_rect": NSStringFromRect(table.rect(ofRow: anchorRow)), "table_visible": NSStringFromRect(table.visibleRect)]
        }
        workspaceTestSelectCalls = []; workspaceTestTableChanges = []
        let watch = NotificationCenter.default.addObserver(forName: NSTableView.selectionDidChangeNotification, object: rowTable, queue: nil) { note in
            workspaceTestTableChanges.append(Array((note.object as? NSTableView)?.selectedRowIndexes ?? []))
        }
        var observedMouse: [[String: Any]] = []
        let mouseWatch = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .leftMouseUp]) { event in
            observedMouse.append(["type": event.type.rawValue, "click_count": event.clickCount, "window": event.windowNumber,
                                  "location": NSStringFromPoint(event.locationInWindow), "event_window": event.window?.windowNumber ?? -1,
                                  "first_responder_at": w.firstResponder.map { String(describing: type(of: $0)) } ?? "none"])
            return event
        }
        defer { NotificationCenter.default.removeObserver(watch); if let mouseWatch { NSEvent.removeMonitor(mouseWatch) } }
        post(.leftMouseDown, at: center, in: w); post(.leftMouseUp, at: center, in: w)
        // click_count 2: the second down/up pair at the same hit-checked point carries clickCount 2 well inside the system
        // double-click interval, so AppKit receives one genuine double-click; the default 1 sends exactly the old single click.
        if clickCount == 2 {
            await sleep(min(0.05, NSEvent.doubleClickInterval / 4))
            post(.leftMouseDown, at: center, in: w, clickCount: 2); post(.leftMouseUp, at: center, in: w, clickCount: 2)
        }
        await sleep(0.6)
        let target = String(id.dropFirst(4))
        if id.hasPrefix("row-") {
            for _ in 0..<20 where workspace?.selection != target { await sleep(0.1) }
            guard workspace?.selection == target else {
                // 只读诊断：表格自己的点击/选中行、命中视图是否在这一行里、各行挂着的锚点、清单选择回调是否被调用。
                let rv = rowTable?.rowView(atRow: row, makeIfNecessary: false)
                let anchors = TestTargets.anchors.flatMap { key, list in list.compactMap(\.view).filter { key.hasPrefix("row-") && $0.window != nil }
                    .map { "\($0.probeID.suffix(6))@\(TestTargets.row(of: $0)?.1 ?? -1)\($0.isHiddenOrHasHiddenAncestor ? "h" : "")" } }.sorted()
                func chain(_ start: NSView?) -> [String] {
                    var result: [String] = [], next = start
                    while let v = next, result.count < 16 {
                        result.append("\(String(describing: type(of: v))) frame=\(v.frame) bounds=\(v.bounds)")
                        next = v.superview
                    }
                    return result
                }
                let content = w.contentView
                let correctedHit = content?.hitTest(content?.superview?.convert(local, from: nil) ?? local)
                let pointInTable = rowTable?.convert(local, from: nil) ?? .zero
                return ["ok": false, "error": "mouse click did not select the intended original item", "id": id, "row": row, "point_row": atRow, "selected": workspace?.selection ?? "",
                        "app_active": NSApp.isActive, "app_key_window": NSApp.keyWindow?.windowNumber ?? -1, "window_number": w.windowNumber,
                        "window_can_key": w.canBecomeKey, "window_visible": w.isVisible, "window_main": w.isMainWindow,
                        "window_sheet": w.attachedSheet?.windowNumber ?? -1,
                        "click_screen": NSStringFromPoint(center), "click_window": NSStringFromPoint(local), "click_table": NSStringFromPoint(pointInTable),
                        "table_bounds": rowTable.map { NSStringFromRect($0.bounds) } ?? "", "table_visible": rowTable.map { NSStringFromRect($0.visibleRect) } ?? "",
                        "row_rect": rowTable.map { NSStringFromRect($0.rect(ofRow: row)) } ?? "", "row_view_frame": rv.map { NSStringFromRect($0.frame) } ?? "",
                        "hit_row": hit.flatMap { h in rowTable.map { $0.row(for: h) } } ?? -1,
                        "hit_chain": chain(hit), "row_chain": chain(rv), "corrected_hit_chain": chain(correctedHit),
                        "windows": NSApp.windows.map { "\($0.windowNumber):visible=\($0.isVisible):key=\($0.isKeyWindow):frame=\($0.frame)" },
                        "hit": hit.map { String(describing: type(of: $0)) } ?? "none", "hit_in_row_view": hit.flatMap { h in rv.map { h.isDescendant(of: $0) } } ?? false,
                        "row_view_selected": rv?.isSelected ?? false, "table_selected": Array(rowTable?.selectedRowIndexes ?? []), "clicked_row": rowTable?.clickedRow ?? -2,
                        "table_changes": workspaceTestTableChanges, "select_calls": workspaceTestSelectCalls, "mouse_dispatch": observedMouse, "rows": rowTable?.numberOfRows ?? -1, "row_anchors": anchors,
                        "key": w.isKeyWindow, "activated": activated, "first_responder": w.firstResponder.map { String(describing: type(of: $0)) } ?? "none"]
            }
        }
        let hitAfter = w.contentView?.hitTest(w.contentView?.superview?.convert(local, from: nil) ?? local)
        hitState["hit_same_after"] = hitAfter === hit
        hitState["first_responder_after"] = w.firstResponder.map { String(describing: type(of: $0)) } ?? "none"
        return ["geometry": geometry, "hit_state": hitState, "ok": true, "id": id, "click_count": clickCount, "mouse_dispatch": observedMouse,
                "first_responder": w.firstResponder.map { String(describing: type(of: $0)) } ?? "none",
                "hit": hit.map { String(describing: type(of: $0)) } ?? "none", "sheet": w !== window,
                "located_by": nodes().contains { $0.id == id } ? "accessibility" : "workbench_frame", "control_redirect": redirected, "fraction_point": explicit.map { [Double($0.x), Double($0.y)] } ?? [Double](),
                "probe_frame": [Double(node.frame.minX), Double(node.frame.minY), Double(node.frame.width), Double(node.frame.height)], "probe_roles": Array(Set(probeRoles)).sorted(), "probe_hits": sampled, "scrolled": scrolled, "unbuilt_row": unbuilt, "row": row, "point_row": atRow, "selected": workspace?.selection ?? "", "key": w.isKeyWindow, "activated": activated]
    }

    func key(_ chars: String, _ modifiers: [String], code: UInt16 = 0) async {
        guard let w = testWindows().first else { return }
        var flags: NSEvent.ModifierFlags = []
        if modifiers.contains("command") { flags.insert(.command) }
        if modifiers.contains("shift") { flags.insert(.shift) }
        for type in [NSEvent.EventType.keyDown, .keyUp] {
            if let e = NSEvent.keyEvent(with: type, location: .zero, modifierFlags: flags, timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: w.windowNumber,
                                        context: nil, characters: chars, charactersIgnoringModifiers: chars.lowercased(), isARepeat: false, keyCode: code) { deliverTestEvent(e) }
        }
        await sleep(0.6)
    }

    /// 只读：本测试窗口无障碍树中与探针相交的元素（Cocoa 与 AX 两种屏幕坐标都比对），以及全部弹出/菜单按钮类元素（最多30个），
    /// 给出类名、角色、子角色、标题、描述、值、标识、帧与可用动作。仅测试诊断，不执行任何动作。
    func axNear(_ frame: NSRect) -> (matches: [(NSObject, [String: Any])], menuLike: [[String: Any]], visited: Int) {
        var matches: [(NSObject, [String: Any])] = [], menuLike: [[String: Any]] = [], visited = 0
        let screenHeight = NSScreen.screens.first?.frame.height ?? 0
        let flipped = NSRect(x: frame.minX, y: screenHeight - frame.maxY, width: frame.width, height: frame.height)
        func describe(_ o: NSObject, _ f: NSRect) -> [String: Any] {
            ["class": String(describing: type(of: o)), "role": String(describing: o.accessibilityAttributeValue(.role) ?? ""),
             "subrole": String(describing: o.accessibilityAttributeValue(.subrole) ?? ""), "title": String(describing: o.accessibilityAttributeValue(.title) ?? ""),
             "description": String(describing: o.accessibilityAttributeValue(.description) ?? ""), "value": String(describing: o.accessibilityAttributeValue(.value) ?? ""),
             "identifier": String(describing: o.accessibilityAttributeValue(.identifier) ?? ""), "frame": NSStringFromRect(f),
             "actions": o.accessibilityActionNames().map(\.rawValue)]
        }
        func walk(_ o: NSObject, _ depth: Int) {
            guard depth < 60, visited < 6000 else { return }
            visited += 1
            let pos = (o.accessibilityAttributeValue(.position) as? NSValue)?.pointValue
            let size = (o.accessibilityAttributeValue(.size) as? NSValue)?.sizeValue
            if let pos, let size, size.width > 0, size.height > 0 {
                let f = NSRect(origin: pos, size: size)
                let role = String(describing: o.accessibilityAttributeValue(.role) ?? "")
                if f.intersects(frame) || f.intersects(flipped) { matches.append((o, describe(o, f))) }
                if ["AXPopUpButton", "AXMenuButton", "AXComboBox"].contains(role), menuLike.count < 30 { menuLike.append(describe(o, f)) }
            }
            for child in (o.accessibilityAttributeValue(.children) as? [NSObject]) ?? [] { walk(child, depth + 1) }
        }
        for w in testWindows() { walk(w, 0) }
        return (matches, menuLike, visited)
    }

    func nativeStep(_ step: [String: Any]) async -> [String: Any] {
        let limit = step["timeout"] as? Double ?? 10
        // 仅 --smoke-test 隔离 Support 与受信虚构 origin 上的网页面板：把测试声明交给现有 runStep，不新增接口或正式入口。
        if let declared = step["web_step"] as? [String: Any] {
            guard smoke, testModeAllowed(), surface == "web", let web = webView, let origin = testOrigin, origin.matches(web.url) else {
                return ["ok": false, "error": "web_step only runs in the smoke test on the web surface of the test origin", "surface": surface]
            }
            let value = await runStep(web, declared)
            return ["ok": (value as? [String: Any])?["ok"] as? Bool == true, "web": value]
        }
        if let faults = step["faults"] as? [String] { workspaceTestFaults = faults; return ["ok": true, "faults": faults] }
        // 系统文件选择框在这里无法自动操作：声明下一次点“选择照片或 PDF…”交回的文件（null 为取消），走弹出层同一个选取结果处理；这不是真实选择框测试。
        if let pick = step["pick"] {
            let files = (pick as? [String])?.map { URL(fileURLWithPath: $0) }
            workspaceTestPicks.append(files); return ["ok": true, "pick": files?.map(\.lastPathComponent) ?? ["cancel"]]
        }
        // 仅测试：拖动。沿目标探针的真实屏幕范围，从 from 到 to（相对 0..1，左上为原点）向本测试窗口发 mouseDown→多次 leftMouseDragged→mouseUp；
        // 不赋值任何范围或绑定，结果由界面读回（例如 wrong-add-region-status）。用法：{"drag":"wrong-add-photo-stage","from":[0.1,0.2],"to":[0.6,0.7],"steps":6}
        if let id = step["drag"] as? String {
            guard smoke, TestTargets.enabled else { return ["ok": false, "error": "drag only runs in the native smoke test", "id": id] }
            guard let from = (step["from"] as? [NSNumber])?.map(\.doubleValue), let to = (step["to"] as? [NSNumber])?.map(\.doubleValue),
                  from.count == 2, to.count == 2, (from + to).allSatisfy({ $0.isFinite && $0 >= 0 && $0 <= 1 }) else {
                return ["ok": false, "error": "drag needs from and to as two numbers in [0,1]", "id": id]
            }
            _ = await reveal(id)
            prepareTestRender()
            guard let node = find(id) else { return ["ok": false, "error": "control not found", "id": id] }
            let at = { (f: [Double]) in NSPoint(x: node.frame.minX + node.frame.width * CGFloat(f[0]), y: node.frame.maxY - node.frame.height * CGFloat(f[1])) }
            let a = at(from), b = at(to)
            guard let w = testWindows().first(where: { $0.frame.contains(a) && $0.frame.contains(b) }) else { return ["ok": false, "error": "drag outside the test window", "id": id] }
            if !w.isKeyWindow { if quietNativeTest { w.makeKey() } else { NSApp.activate(ignoringOtherApps: true); w.makeKeyAndOrderFront(nil); await sleep(0.5) } }
            let local = w.convertFromScreen(NSRect(origin: a, size: .zero)).origin
            let hit = w.contentView?.hitTest(w.contentView?.superview?.convert(local, from: nil) ?? local)
            let count = max(2, min(20, (step["steps"] as? NSNumber)?.intValue ?? 6))
            post(.leftMouseDown, at: a, in: w)
            for i in 1...count {
                let t = CGFloat(i) / CGFloat(count)
                post(.leftMouseDragged, at: NSPoint(x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t), in: w); await sleep(0.03)
            }
            post(.leftMouseUp, at: b, in: w)
            await sleep(0.5)
            return ["ok": true, "id": id, "from_screen": NSStringFromPoint(a), "to_screen": NSStringFromPoint(b), "steps": count,
                    "hit": hit.map { String(describing: type(of: $0)) } ?? "none", "probe_frame": NSStringFromRect(node.frame)]
        }
        // 仅测试：菜单式选择。在目标探针范围内找真实 NSPopUpButton，经其菜单 performActionForItem（控件自身 target-action，与家长选中菜单项同一动作）
        // 选中标题为 item 的项；不弹系统菜单、不写 SwiftUI 绑定，读回控件当前所选标题。用法：{"select":"wrong-filter-state","item":"待核"}
        // 仅测试：列表行选择。找到锚点所在的真实 NSTableView/NSOutlineView 行，经表格自身 selectRowIndexes（其选择变化通知/委托
        // 把选择交给界面）选中该行；不调用 Workspace.select、不写 store.record。如实标为 Cocoa 表格选择动作，不是鼠标点击。
        // 读回表格选中行、表格 target/action、store 最终选中的记录（只读）与详情探针。用法：{"select_row":"wrong-row-1"}
        // 仅测试：标准编辑动作。对本测试窗口当前第一响应者（NSTextView/字段编辑器）发出真实 NSResponder selectAll:（与“编辑→全选”同一动作）；
        // 不改文字、不写绑定、不发全局按键、不激活、不打开菜单。读回前后文字与选区，只有文字未变且完整选中才 ok。用法：{"edit":"selectAll"}
        // 仅测试：显式显露。调用现有 reveal（真实 NSScrollView/表格逐行显露），渲染准备后按同一 ID 重新取，读回是否存在、可见与位置；
        // 不改选择/记录/绑定，不开关详情，不按别的文字匹配；不存在或不可见如实 false。用法：{"reveal":"wrong-row-4"}
        if let id = step["reveal"] as? String {
            guard smoke, TestTargets.enabled else { return ["ok": false, "error": "reveal only runs in the native smoke test", "id": id] }
            let scrolled = await reveal(id)
            prepareTestRender()
            guard let (view, _) = TestTargets.live(id) else { return ["ok": false, "error": "control not found", "id": id, "scrolled": scrolled] }
            let visible = onScreen(view), frame = view.window.map { $0.convertToScreen(view.convert(view.bounds, to: nil)) } ?? .zero
            return ["ok": visible, "id": id, "visible": visible, "scrolled": scrolled, "frame": NSStringFromRect(frame),
                    "method": "existing reveal helper (real NSScrollView / table row scrolling)"]
        }
        if let action = step["edit"] as? String {
            guard smoke, TestTargets.enabled else { return ["ok": false, "error": "edit only runs in the native smoke test"] }
            guard action == "selectAll" else { return ["ok": false, "error": "unsupported edit action", "edit": action] }
            guard let w = testWindows().first(where: { $0.firstResponder is NSTextView }), let tv = w.firstResponder as? NSTextView else {
                return ["ok": false, "error": "no text view or field editor is first responder in the test windows", "edit": action]
            }
            let before = tv.string
            let sent = NSApp.sendAction(#selector(NSText.selectAll(_:)), to: tv, from: nil)
            await sleep(0.2)
            let range = tv.selectedRange(), length = (tv.string as NSString).length
            return ["ok": sent && tv.string == before && range.location == 0 && range.length == length, "edit": action,
                    "method": "actual responder edit action (selectAll: sent to the first responder), not a Command-A keyboard shortcut",
                    "action_sent": sent, "text_unchanged": tv.string == before, "selected_location": range.location,
                    "selected_length": range.length, "utf16_length": length, "responder": String(describing: type(of: tv)), "field_editor": tv.isFieldEditor]
        }
        if let id = step["select_row"] as? String {
            guard smoke, TestTargets.enabled else { return ["ok": false, "error": "select_row only runs in the native smoke test", "id": id] }
            _ = await reveal(id)
            prepareTestRender()
            guard let (anchor, _) = TestTargets.live(id), let (table, row) = TestTargets.row(of: anchor) else {
                return ["ok": false, "error": "row anchor not found in a table", "id": id]
            }
            let before = table.selectedRow
            table.selectRowIndexes(IndexSet(integer: row), byExtendingSelection: false)
            await sleep(0.6)
            prepareTestRender()
            let expected = Int(id.split(separator: "-").last ?? "")
            let record = workspace?.record
            let detail = record.map { find("wrong-recognize-\($0)") != nil } ?? false
            return ["ok": table.selectedRow == row && record != nil && (expected == nil || record == expected), "id": id,
                    "via": "NSTableView selectRowIndexes (Cocoa selection through the table's own delegate/notification)",
                    "row": row, "selected_before": before, "selected_row": table.selectedRow, "record": record ?? -1, "expected_record": expected ?? -1,
                    "detail_probe_found": detail, "table_class": String(describing: type(of: table)),
                    "action": table.action.map { NSStringFromSelector($0) } ?? "", "target": table.target.map { String(describing: type(of: $0)) } ?? "",
                    "delegate": table.delegate.map { String(describing: type(of: $0)) } ?? ""]
        }
        if let id = step["select"] as? String {
            guard smoke, TestTargets.enabled else { return ["ok": false, "error": "select only runs in the native smoke test", "id": id] }
            guard let title = step["item"] as? String else { return ["ok": false, "error": "select needs item", "id": id] }
            _ = await reveal(id)
            guard let node = find(id) else { return ["ok": false, "error": "control not found", "id": id] }
            // 只读诊断（仅本测试窗口）：探针中心的真实命中链，以及探针范围内全部 NSControl 的类名、标题、菜单、动作与目标。
            var controls: [NSControl] = []
            func collect(_ v: NSView) { if let c = v as? NSControl { controls.append(c) }; v.subviews.forEach(collect) }
            for w in testWindows() { if let c = w.contentView { collect(c) } }
            func screenRect(_ v: NSView) -> NSRect { guard let w = v.window else { return .zero }; return w.convertToScreen(v.convert(v.bounds, to: nil)) }
            let inside = controls.filter { !$0.isHiddenOrHasHiddenAncestor && node.frame.intersects(screenRect($0)) }
            var chain: [String] = []
            let center = NSPoint(x: node.frame.midX, y: node.frame.midY)
            if let w = testWindows().first(where: { $0.frame.contains(center) }) {
                let local = w.convertFromScreen(NSRect(origin: center, size: .zero)).origin
                var v = w.contentView?.hitTest(w.contentView?.superview?.convert(local, from: nil) ?? local)
                while let x = v, chain.count < 14 { chain.append(String(describing: type(of: x))); v = x.superview }
            }
            let described: [[String: Any]] = inside.map { c in
                ["class": String(describing: type(of: c)), "frame": NSStringFromRect(screenRect(c)), "title": (c as? NSButton)?.title ?? "",
                 "has_menu": c.menu != nil, "menu_items": c.menu?.items.map(\.title) ?? [], "popup": c is NSPopUpButton,
                 "action": c.action.map { NSStringFromSelector($0) } ?? "", "target": c.target.map { String(describing: type(of: $0)) } ?? ""]
            }
            // 选择：探针范围内控件自身菜单（NSPopUpButton 或带菜单的控件）里标题等于 item 的项，经该菜单 performActionForItem 走原 target-action；
            // 不弹系统菜单、不激活、不写 SwiftUI 绑定。读回：探针显示的当前所选值（与界面同一状态）及 NSPopUpButton 的所选标题。
            // 分段控件（SwiftUI 分段 Picker 背后真实的 NSSegmentedControl）：按控件自身的分段标签找到目标段，设为选中并经控件自身
            // target-action 发出（与点选同一动作）；不写 SwiftUI 绑定。若确实换了段，探针显示的状态也必须随之改变才算通过。
            if let seg = inside.compactMap({ $0 as? NSSegmentedControl }).first {
                let labels = (0..<seg.segmentCount).map { seg.label(forSegment: $0) ?? "" }
                guard let index = labels.firstIndex(of: title) else {
                    return ["ok": false, "error": "segment label not found", "id": id, "item": title, "labels": labels,
                            "class": String(describing: type(of: seg)), "hit_chain": chain]
                }
                let selectedBefore = seg.selectedSegment, before = find(id)?.text ?? ""
                seg.selectedSegment = index
                let sent = seg.sendAction(seg.action, to: seg.target)
                await sleep(0.5)
                let after = find(id)?.text ?? ""
                let changed = selectedBefore == index || after != before
                return ["ok": sent && seg.selectedSegment == index && changed, "id": id, "item": title, "via": "segmented target-action",
                        "class": String(describing: type(of: seg)), "labels": labels, "selected_before": selectedBefore, "selected_segment": seg.selectedSegment,
                        "action_sent": sent, "probe_text_before": before, "probe_text_after": after,
                        "action": seg.action.map { NSStringFromSelector($0) } ?? "", "target": seg.target.map { String(describing: type(of: $0)) } ?? "",
                        "hit_chain": chain]
            }
            let holder = inside.first { c in ((c as? NSPopUpButton)?.menu ?? c.menu)?.items.contains { $0.title == title } == true }
            guard let control = holder, let menu = (control as? NSPopUpButton)?.menu ?? control.menu,
                  let index = menu.items.firstIndex(where: { $0.title == title }) else {
                // 没有 AppKit 菜单控件：读本窗口的无障碍树（只读）。只在元素支持 AXIncrement/AXDecrement 时逐步调整到目标值；
                // 不执行 AXPress/AXShowMenu（会弹出真实菜单），不写绑定。
                let ax = axNear(node.frame)
                var axResult: [String: Any] = [:]
                if let (element, info) = ax.matches.first(where: { m in
                    let actions = m.1["actions"] as? [String] ?? []
                    return ["AXPopUpButton", "AXMenuButton", "AXComboBox"].contains(m.1["role"] as? String ?? "") && (actions.contains("AXIncrement") || actions.contains("AXDecrement"))
                }) {
                    let value = { String(describing: element.accessibilityAttributeValue(.value) ?? "") }
                    var steps: [String] = [value()]
                    for action in [NSAccessibility.Action.increment, .decrement] where (info["actions"] as? [String] ?? []).contains(action.rawValue) {
                        for _ in 0..<12 where value() != title { element.accessibilityPerformAction(action); await sleep(0.2); steps.append(value()) }
                        if value() == title { break }
                    }
                    axResult = ["ax_selected": value() == title, "ax_steps": steps, "ax_element": info]
                    if value() == title {
                        return ["ok": true, "id": id, "item": title, "via": "accessibility increment/decrement", "ax_value": value(), "ax": axResult, "hit_chain": chain]
                    }
                }
                let probeFrame = node.frame, screenHeight = NSScreen.screens.first?.frame.height ?? 0
                let appAX = await Task.detached { axAppDescribe(probe: probeFrame, screenHeight: screenHeight) }.value
                return ["ok": false, "error": "no menu item with this title under this probe", "id": id, "item": title, "hit_chain": chain,
                        "controls": described, "popups_in_windows": controls.filter { $0 is NSPopUpButton }.count, "controls_in_windows": controls.count,
                        "ax_matches": ax.matches.map(\.1), "ax_menu_like": ax.menuLike, "ax_visited": ax.visited, "ax_attempt": axResult, "ax_app": appAX]
            }
            menu.performActionForItem(at: index)
            await sleep(0.5)
            let readback = find(id)?.text ?? ""
            let selected = (control as? NSPopUpButton)?.titleOfSelectedItem ?? ""
            return ["ok": readback == title || selected == title, "id": id, "item": title, "probe_text": readback, "selected": selected,
                    "class": String(describing: type(of: control)), "hit_chain": chain, "controls": described]
        }
        if let id = step["click"] as? String {
            // fraction 只在步骤明确给出时使用；没有就照旧点中心或原有控件定位。
            let fraction = step["fraction"].map { ($0 as? [NSNumber])?.map(\.doubleValue) ?? [Double.nan] }
            // click_count 只接受1或2（缺省1，原单击）；其他值由 click 拒绝，不发任何事件。
            let count = step["click_count"].map { v -> Int in guard let n = (v as? NSNumber)?.doubleValue, n == 1 || n == 2 else { return 0 }; return Int(n) } ?? 1
            return await click(id, contains: step["contains"] as? String ?? "", fraction: fraction, clickCount: count)
        }
        if let prefix = step["click_prefix"] as? String {
            let id = nodes().first(where: { $0.id.hasPrefix(prefix) && $0.frame.width > 0 })?.id ?? TestTargets.anchors.keys.sorted().first { $0.hasPrefix(prefix) && TestTargets.live($0) != nil }
            guard let id else { return ["ok": false, "error": "control not found", "prefix": prefix] }
            return await click(id)
        }
        if let text = step["find_text"] as? String {
            let start = Date(), absent = step["absent"] as? Bool == true
            var sweeps = 0
            while Date().timeIntervalSince(start) < limit {
                let hits = nodes().filter { $0.text.contains(text) && $0.frame.width > 0 }
                if absent {
                    let anywhere = TestTargets.anchors.keys.filter { (TestTargets.live($0)?.1 ?? "").contains(text) }
                    if hits.isEmpty && anywhere.isEmpty { return ["ok": true, "text": text, "absent": true] }
                } else {
                    var visible = await shown(text), revealed = false
                    // 窗口里已看得到就直接用，不滚动；还看不到时文字可能在还没建出来的末尾行：等清单读完 1 秒后，最多两遍按真实表格
                    // 有界往下翻，只认翻出后真正显示的文字。absent 的判断不变。
                    if visible.isEmpty && hits.isEmpty && sweeps < 2 && Date().timeIntervalSince(start) >= 1 {
                        sweeps += 1; visible = await revealUnbuiltText(text); revealed = !visible.isEmpty
                    }
                    if !visible.isEmpty || !hits.isEmpty {
                        var result: [String: Any] = ["ok": true, "text": text, "ax_ids": hits.map(\.id).filter { !$0.isEmpty }, "shown_ids": visible]
                        if revealed { result["revealed_unbuilt_row"] = true }
                        return result
                    }
                }
                await sleep(0.25)
            }
            return ["ok": false, "error": "timeout", "text": text, "absent": absent]
        }
        if let text = step["type"] as? String {
            guard let w = testWindows().first, let tv = w.firstResponder as? NSTextView else { return ["ok": false, "error": "no focused text field"] }
            // 真实按键：逐字投递 keyDown/keyUp，走文本框自己的 keyDown → interpretKeyEvents → insertText。
            for ch in text {
                // 换行是真实的 Return 键（keyCode 36，字符 \r）。字段编辑器里按 Apple 文档用 Option-Return 插入换行
                // （单独 Return 会结束编辑）；普通文本视图用 Return 的标准换行。其他字符照旧。
                let newline = ch == "\n" || ch == "\r\n" || ch == "\r"
                let chars = newline ? "\r" : String(ch)
                let flags: NSEvent.ModifierFlags = newline && tv.isFieldEditor ? [.option] : []
                let code: UInt16 = newline ? 36 : 0
                for type in [NSEvent.EventType.keyDown, .keyUp] {
                    if let e = NSEvent.keyEvent(with: type, location: .zero, modifierFlags: flags, timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: w.windowNumber,
                                                context: nil, characters: chars, charactersIgnoringModifiers: chars, isARepeat: false, keyCode: code) { deliverTestEvent(e) }
                }
            }
            await sleep(0.8)
            // 只认真实按键送达；不再用 insertText 直接写入文本框。
            var result: [String: Any] = ["ok": tv.string.contains(text), "responder": String(describing: type(of: tv)), "method": "key_events",
                                         "field": String(tv.string.prefix(80)), "sheet_dirty": workspace?.sheetDirty == true]
            // 指定了目标控件时：输入必须恰好落在那个控件里（正在编辑的控件与它的位置重合），且内容正好是这次输入的文字。
            if let target = step["into"] as? String {
                let editing: NSView = tv.isFieldEditor ? (tv.delegate as? NSView ?? tv) : tv
                let anchor = TestTargets.live(target)?.0
                let same = anchor != nil && editing.window === anchor?.window
                    && editing.convert(editing.bounds, to: nil).intersects(anchor.map { $0.convert($0.bounds, to: nil) } ?? .zero)
                result["ok"] = same && tv.string == text
                result["into"] = target; result["same_control"] = same; result["exact"] = tv.string == text; result["editing"] = String(describing: type(of: editing))
            }
            return result
        }
        if let chars = step["key"] as? String {
            await key(chars, step["modifiers"] as? [String] ?? [], code: UInt16(step["code"] as? Int ?? 0)); return ["ok": true, "key": chars]
        }
        if let id = step["until"] as? String {
            let start = Date(), wanted = step["contains"] as? String ?? "", absent = step["absent"] as? Bool == true
            while Date().timeIntervalSince(start) < limit {
                let found = find(id, contains: wanted)
                if absent ? found == nil : found != nil { return ["ok": true, "id": id, "text": found?.text ?? ""] }
                await sleep(0.25)
            }
            let near = nodes().filter { !$0.id.isEmpty }.prefix(80).map { $0.id + ": " + String($0.text.prefix(60)) }
            return ["ok": false, "error": "timeout", "id": id, "contains": wanted, "visible_ids": Array(near), "ax_nodes": nodes().count,
                    "registered": TestTargets.anchors.keys.sorted().filter { TestTargets.live($0) != nil }.prefix(80).map { $0 + ": " + String((TestTargets.live($0)?.1 ?? "").prefix(60)) }]
        }
        switch step["native"] as? String ?? "" {
        case "snapshot":
            await snapshot(step["name"] as? String ?? "native")
            if let sheet = window?.attachedSheet, let dir = environment["FAMILY_DESKTOP_TEST_SNAPSHOT_DIR"], let v = sheet.contentView,
               let rep = v.bitmapImageRepForCachingDisplay(in: v.bounds) {
                v.cacheDisplay(in: v.bounds, to: rep)
                try? rep.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: dir).appendingPathComponent((step["name"] as? String ?? "native") + "-sheet.png"))
            }
            return ["ok": true]
        case "dirty": return ["ok": true, "dirty": workspace?.hasUnsavedInput == true]
        case "web_login", "web_logout":
            // 虚构登录（测试声明的虚构账号）：在网页版自己的登录页里填写并提交，或用网页自己的退出请求；原生端不碰 cookie。
            // 测试：原始真实点击后，登录窗口在之后的事件循环里才建好；只等已有的 loginWeb 出现（最多 10 秒），
            // 不另开窗口、不调用登录接口、不重复点击，超时仍按原样失败。
            if step["native"] as? String == "web_login", loginWeb == nil, surface != "web" {
                let opened = Date()
                while loginWeb == nil, Date().timeIntervalSince(opened) < 10 { await sleep(0.1) }
            }
            guard let web = loginWeb ?? webView, loginWeb != nil || surface == "web" || step["native"] as? String == "web_logout" else { return ["ok": false, "error": "web tools not open"] }
            let login = (try? JSONSerialization.jsonObject(with: Data((environment["FAMILY_DESKTOP_TEST_LOGIN"] ?? "[]").utf8))) as? [String] ?? []
            let script: String
            if step["native"] as? String == "web_login" {
                guard login.count == 2 else { return ["ok": false, "error": "no fictional login"] }
                let quoted = login.map { String(data: try! JSONSerialization.data(withJSONObject: [$0]), encoding: .utf8)!.dropFirst().dropLast() }
                script = "document.getElementById('username').value=\(quoted[0]);document.getElementById('password').value=\(quoted[1]);document.getElementById('loginForm').requestSubmit();'submitted'"
            } else {
                script = "fetch('/api/parent/logout',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Family-Login':'1'},body:'{}'}).then(r=>r.status)"
            }
            let start = Date()
            // 测试：等已有登录页真正可用（地址已是 /login、载入完、readyState complete 且有 loginForm），有上限地让出等待最多 30 秒
            // （冷启动实测读原有 cookie 约 10.8 秒，不是放宽产品时序）；没准备好就明确失败返回，不执行任何填表、提交或登录脚本。
            var ready = step["native"] as? String != "web_login"
            while !ready, Date().timeIntervalSince(start) < 30 {
                if web.url?.path.hasSuffix("login") == true, !web.isLoading,
                   (try? await web.evaluateJavaScript("document.readyState==='complete'&&document.getElementById('loginForm')?1:0")) as? Int == 1 { ready = true; break }
                await sleep(0.25)
            }
            guard ready else { return ["ok": false, "error": "login page not ready", "url_path": web.url?.path ?? "", "loading": web.isLoading, "waited": Date().timeIntervalSince(start)] }
            let value = try? await web.callAsyncJavaScript(script.hasPrefix("fetch") ? "return await " + script : "return (()=>{" + script.replacingOccurrences(of: ";'submitted'", with: ";return 'submitted'") + "})()", contentWorld: .page)
            await sleep(1.5)
            return ["ok": value != nil, "result": value.map { "\($0)" } ?? "", "url_path": web.url?.path ?? ""]
        case "wait_surface":
            // 测试：真实点击之后有上限地让出等待，直到已有网页真正显示、载入完，并确实打开同一事项的作业反馈框，再读原有状态断言；超时如实失败。
            // 网页 revealTaskLink 打开事项后即用 history.replaceState 清掉 #task=，所以不看地址里的 #，地址也从不单独算就绪：只读核对
            // 实际 #taskDialog 已打开、可见、无错误，且 #taskForm 的 id 字段与声明事项逐字完整相等（AGENT-1 不能匹配 AGENT-12）。
            // 只读 DOM（隔离脚本世界），不调用网页函数、不点击、不改地址；每次核对有原生时限，总等待仍是声明上限（默认 15 秒）。
            let want = step["surface"] as? String ?? "web", task = step["task"] as? String ?? ""
            let limit = step["timeout"] as? Double ?? 15
            let begin = Date()
            // test_native_surface_ready.cjs 按原文执行这段核对；task 是声明的事项编号。
            let taskDialogCheck = #"""
            try {
              if (typeof task !== 'string' || !task) return 'no-task';
              const dialog = document.getElementById('taskDialog');
              if (!dialog || dialog.tagName !== 'DIALOG') return 'no-dialog';
              if (!dialog.open) return 'closed';
              const style = getComputedStyle(dialog), box = dialog.getBoundingClientRect();
              if (style.display === 'none' || style.visibility === 'hidden' || !(box.width > 0 && box.height > 0)) return 'hidden';
              const form = dialog.querySelector('form#taskForm'), field = form && form.elements.namedItem('id');
              if (!field || typeof field.value !== 'string') return 'no-field';
              if (field.value !== task) return 'other-task';
              const error = dialog.querySelector('#taskError');
              if (error && error.textContent.trim()) return 'error';
              return 'ready';
            } catch (e) { return 'error: ' + e; }
            """#
            let declared = String(data: try! JSONSerialization.data(withJSONObject: [task]), encoding: .utf8)!
            var dialog = ""
            func ready() async -> Bool {
                guard surface == want else { return false }
                guard want == "web" else { return true }
                guard let web = webView, !web.isHidden, !web.isLoading else { return false }
                guard !task.isEmpty else { return true }
                let seen = await page(web, "const task = " + declared + "[0];\n" + taskDialogCheck, timeout: max(1, limit - Date().timeIntervalSince(begin)))
                dialog = seen as? String ?? seen.map { String(describing: $0) } ?? "nil"
                return dialog == "ready"
            }
            var ok = await ready()
            while !ok, Date().timeIntervalSince(begin) < limit { await sleep(0.1); ok = await ready() }
            return ["ok": ok, "surface": surface, "web_visible": webView?.isHidden == false, "web_url": webView?.url?.absoluteString ?? "", "task_dialog": dialog, "waited": Date().timeIntervalSince(begin)]
        case "login_cookie_delay":
            // 仅 --smoke-test：下一次打开登录时，读原有登录 cookie 之前一次性、有上限（≤8 秒）地让出等待，真实走“关闭准备中的窗口、重开、旧读取迟到”。
            testCookieDelay = min(max((step["seconds"] as? NSNumber)?.doubleValue ?? 0, 0), 8)
            return ["ok": testCookieDelay > 0, "seconds": testCookieDelay]
        case "close_login":
            // 与登录窗口自己的关闭按钮同一路径（performClose → windowWillClose），不直接清空字段。
            guard let w = loginWindow else { return ["ok": false, "error": "no login window"] }
            let closing = loginGeneration
            w.performClose(nil); await sleep(0.6)
            return ["ok": !w.isVisible && loginWindow == nil, "closed_generation": closing, "login_generation": loginGeneration, "windows": NSApp.windows.filter(\.isVisible).count]
        case "wait_state":
            // 仅 --smoke-test：有上限地让出等待，直到可见窗口数、是否有登录窗口、已忽略的迟到读取次数达到声明值；超时如实失败。
            let wantWindows = (step["windows"] as? NSNumber)?.intValue, wantLogin = (step["login_window"] as? NSNumber)?.boolValue
            let wantLate = (step["late_ignored"] as? NSNumber)?.intValue ?? 0, limit = (step["timeout"] as? NSNumber)?.doubleValue ?? 10
            let begin = Date()
            func visible() -> Int { NSApp.windows.filter(\.isVisible).count }
            func met() -> Bool { (wantWindows.map { visible() == $0 } ?? true) && (wantLogin.map { (loginWindow != nil) == $0 } ?? true) && testLateIgnored >= wantLate }
            while !met(), Date().timeIntervalSince(begin) < limit { await sleep(0.1) }
            return ["ok": met(), "windows": visible(), "login_window": loginWindow != nil, "login_generation": loginGeneration, "late_ignored": testLateIgnored, "waited": Date().timeIntervalSince(begin)]
        case "fixture_get":
            // 只给虚构后台的测试控制地址（/__fixture/…），不带任何 cookie。
            guard let path = step["path"] as? String, path.hasPrefix("/__fixture/"), let origin = config.policy?.origin else { return ["ok": false] }
            let reply = try? await URLSession(configuration: .ephemeral).data(from: origin.url.appendingPathComponent(String(path.dropFirst())))
            return ["ok": (reply?.1 as? HTTPURLResponse)?.statusCode == 200, "path": path]
        case "discard_next": testDiscardNext = true; return ["ok": true]
        case "saved_frame":
            // 像 App 从历史保存的窗口框启动：系统按保存的框直接设窗口（不经最小尺寸和拖动判断）。
            guard let window else { return ["ok": false] }
            var f = window.frame; f.size.width = CGFloat(step["frame_width"] as? Double ?? 360)
            window.setFrame(f, display: true); await sleep(0.5)
            return ["ok": true, "window_width": Double(window.frame.width)]
        case "reopen":
            // 仅测试：丢掉内存里的工作台 Store，再经原 API 从后台重新读同一孩子、同一天（不是进程冷启动）。
            // 日历：回到原选中的那一项（原逻辑）。错题本/学习进展（没有原作业也可）：回到同一模式；错题本里原来选中的
            // 记录按原 showRecord 回到同一 ID，由脚本核对原记录。不往表单或记录里塞值，不写输入绑定，不改真实启动/持久化。
            guard let policy = config.policy, let old = workspace, let child = old.childID.isEmpty ? nil : Optional(old.childID) else { return ["ok": false, "error": "nothing open"] }
            let day = old.day, mode = old.mode, keep = old.selection, record = old.record
            if mode == .calendar && keep == nil { return ["ok": false, "error": "nothing open", "mode": mode.rawValue] }
            workspace = nil; showWorkspace(policy); workspace?.childID = child; workspace?.day = day
            await workspace?.load()
            switch mode {
            case .calendar:
                if let keep { workspace?.select(keep) }
                await sleep(0.8)
                return ["ok": workspace?.selected != nil, "mode": mode.rawValue, "selection": workspace?.selection ?? ""]
            case .wrong:
                if let record { workspace?.showRecord(record) } else { workspace?.mode = .wrong }
                await sleep(0.8)
                let found = record.map { id in (workspace?.wrongGroups ?? []).contains { $0.items.contains { $0.id == id } } } ?? true
                return ["ok": workspace?.mode == .wrong && workspace?.record == record && found, "mode": mode.rawValue,
                        "record": record ?? NSNull(), "record_found": found, "child": child, "day": day]
            case .learning:
                workspace?.mode = .learning
                await sleep(0.8)
                return ["ok": workspace?.mode == .learning && workspace?.current?.learning != nil, "mode": mode.rawValue, "child": child, "day": day]
            }
        case "close_attempts":
            guard let window else { return ["ok": false] }
            let dirty = workspace?.hasUnsavedInput == true
            window.performClose(nil); await sleep(0.8)
            let open = self.window === window && window.isVisible
            lastQuitReply = nil
            // 验收实际 Cmd+Q：原来的 perform(afterDelay:) 在 sheet 的事件循环里可能根本没被投递。
            // 系统可能在调用应用委托之前拦住退出；用实际窗口/草稿与后续保存读回验，不伪造委托回执。
            let keyTarget = testWindows().first
            let quitKeyWindow = keyTarget?.isKeyWindow == true
            var keyDeliveredToTarget = false
            let keyWatch = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                if event.windowNumber == keyTarget?.windowNumber, event.modifierFlags.contains(.command),
                   event.charactersIgnoringModifiers?.lowercased() == "q" { keyDeliveredToTarget = true }
                return event
            }
            await key("q", ["command"], code: 12); await sleep(1.5)
            if let keyWatch { NSEvent.removeMonitor(keyWatch) }
            let keyboardReply = lastQuitReply
            // A direct Quit action separately exercises the real App delegate guard, even on an inactive test Mac.
            // Do not infer keyboard focus from successful posted events or invent a cancellation callback.
            lastQuitReply = nil
            let requestsBefore = smokeQuitRequests
            let ownModalBefore = keyTarget != nil && window.attachedSheet === keyTarget && keyTarget?.isVisible == true
            NSApp.terminate(nil); await sleep(0.8)
            let ownModalAfter = keyTarget != nil && window.attachedSheet === keyTarget && keyTarget?.isVisible == true
            return ["ok": true, "dirty": dirty, "window_open_after_close": open, "quit_reply": keyboardReply.map { $0 ? "terminate" : "cancelled" } ?? "none",
                    "quit_key_posted": true, "quit_key_window": quitKeyWindow, "quit_key_delivered_to_target": keyDeliveredToTarget,
                    "guarded_quit_delegate_calls": smokeQuitRequests - requestsBefore,
                    "quit_own_modal_preserved": ownModalBefore && ownModalAfter,
                    "guarded_quit_reply": lastQuitReply.map { $0 ? "terminate" : "cancelled" } ?? "none",
                    "window_open_after_quit": self.window === window && window.isVisible,
                    "still_dirty": workspace?.hasUnsavedInput == true]
        case "set_frame":
            // 仅 --smoke-test：把测试窗口放到声明的非居中位置与大小，之后各步核对窗口框不被工作台改动。
            guard let window, let f = step["frame"] as? [Double], f.count == 4 else { return ["ok": false, "error": "frame needs [x,y,w,h]"] }
            window.setFrame(NSRect(x: f[0], y: f[1], width: f[2], height: f[3]), display: true); await sleep(0.8)
            let w = window.frame
            return ["ok": true, "window_frame": [Double(w.minX), Double(w.minY), Double(w.width), Double(w.height)]]
        case "frame":
            // 实际窗口框与所列控件的屏幕位置（辅助功能框），只读。
            guard let window else { return ["ok": false] }
            await sleep(0.5)
            let w = window.frame, all = nodes()
            var anchors: [String: [Double]] = [:], texts: [String: String] = [:]
            for id in step["ids"] as? [String] ?? [] {
                if let (_, t) = TestTargets.live(id) { texts[id] = t }
                if let n = all.first(where: { $0.id == id && $0.frame.width > 0 }) { anchors[id] = [Double(n.frame.minX), Double(n.frame.minY), Double(n.frame.width), Double(n.frame.height)] }
                else if let (a, _) = TestTargets.live(id), let aw = a.window {
                    let r = aw.convertToScreen(a.convert(a.bounds, to: nil)); anchors[id] = [Double(r.minX), Double(r.minY), Double(r.width), Double(r.height)]
                }
            }
            return ["ok": true, "mode": workspace?.mode.rawValue ?? "", "window_frame": [Double(w.minX), Double(w.minY), Double(w.width), Double(w.height)], "anchors": anchors, "texts": texts,
                    "content_frame": window.contentView.map { let r = window.convertToScreen($0.frame); return [Double(r.minX), Double(r.minY), Double(r.width), Double(r.height)] } ?? []]
        case "documents":
            // 原件窗口（openDocument 另开的同源窗口）：读回它实际载入的地址与页面类型，不新增入口。
            var docs: [[String: Any]] = []
            for w in popups where w !== loginWindow {
                guard let web = w.contentView as? WKWebView else { continue }
                let start = Date()
                while (web.isLoading || web.url == nil) && Date().timeIntervalSince(start) < 8 { await sleep(0.2) }
                let page = try? await web.evaluateJavaScript("JSON.stringify({type:document.contentType,width:document.images[0]?document.images[0].naturalWidth:0})") as? String
                docs.append(["title": w.title, "path": web.url?.path ?? "", "visible": w.isVisible, "key": w.isKeyWindow, "page": page ?? ""])
            }
            return ["ok": !docs.isEmpty, "documents": docs]
        case "close_document":
            // 与原件窗口的关闭按钮同一路径（performClose → windowShouldClose），不是鼠标点击。
            guard let w = popups.last(where: { $0 !== loginWindow }) else { return ["ok": false, "error": "no document window"] }
            w.performClose(nil); await sleep(0.6)
            return ["ok": !w.isVisible && !popups.contains { $0 === w }, "left": popups.count]
        case "state":
            let s = workspace
            return ["ok": true, "child": s?.childID ?? "", "day": s?.day ?? "", "selection": s?.selection ?? "", "error": s?.error ?? "", "mode": s?.mode.rawValue ?? "", "record": s?.record ?? 0, "notice": s?.notice ?? "",
                    "window_frame": window.map { [Double($0.frame.minX), Double($0.frame.minY), Double($0.frame.width), Double($0.frame.height)] } ?? [],
                    "login_required": s?.loginRequired == true, "summary": s?.summary ?? "", "surface": surface, "window_width": Double(window?.frame.width ?? 0), "min_width": Double(window?.minSize.width ?? 0), "content_min_width": Double(window?.contentMinSize.width ?? 0),
                    "drag_clamp": window.map { Double(windowWillResize($0, to: NSSize(width: 360, height: $0.frame.height)).width) } ?? 0, "web_url": webView?.url?.absoluteString ?? "",
                    "groups": (s?.view?.groups ?? []).map { ["subject": $0.subject, "items": $0.items.map(\.id)] },
                    "web_visible": webView?.isHidden == false && surface == "web", "native_visible": nativeVisible, "windows": NSApp.windows.filter(\.isVisible).count,
                    "login_window": loginWindow != nil, "sheet": s?.sheet?.id ?? "", "dirty": s?.hasUnsavedInput == true]
        default: return ["ok": false, "error": "unknown step"]
        }
    }

    func runNativeChecks() async {
        guard let window, config.policy?.origin == testOrigin else { emit(["state": "loaded_untrusted_origin"]); return finishSmoke() }
        if quietNativeTest { window.makeKey() } else { NSApp.activate(ignoringOtherApps: true); window.makeKeyAndOrderFront(nil) }
        await sleep(1.2)
        var results: [[String: Any]] = []
        if quietNativeTest {
            quietSweep()
            emit(["state": "quiet_native", "launch_front_pid": launchFrontPID, "own_pid": ProcessInfo.processInfo.processIdentifier, "windows": quietWindowStates()])
        }
        if let file = environment["FAMILY_DESKTOP_TEST_NATIVE_STEPS"], let data = FileManager.default.contents(atPath: file),
           let list = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] {
            for step in list {
                let name = step["name"] as? String ?? ""
                if let width = step["width"] as? Double { window.setContentSize(NSSize(width: width, height: step["height"] as? Double ?? 860)); await sleep(0.8) }
                quietSweep()
                let frontBefore = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? -1
                let activationsBefore = ownActivationCount
                let windowsBefore = quietNativeTest ? quietWindowStates() : []
                var result = await nativeStep(step)
                quietSweep()
                if quietNativeTest {
                    // 每一步前后都核前台：必须仍是启动时家长的前台应用，不能是本 App；只在结束后恢复不算。
                    let frontAfter = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? -1
                    result["front_pid_before"] = frontBefore; result["front_pid_after"] = frontAfter
                    let windowsAfter = quietWindowStates()
                    result["windows_before"] = windowsBefore; result["windows_after"] = windowsAfter
                    if !quietWindowsHidden(windowsBefore) || !quietWindowsHidden(windowsAfter) {
                        result["ok"] = false; result["error"] = "a test window was on screen, opaque or accepted real mouse events during a quiet native step"
                    }
                    // 本 App 抢焦点才失败：这一步里本 App 被激活过、现在是 active，或步前/步后前台就是本 App。
                    // 其他应用之间的切换（家长正常用电脑）只记录，不算失败。
                    let own = ProcessInfo.processInfo.processIdentifier
                    for (k, v) in ownFocusState() { result[k] = v }
                    result["own_activations_during_step"] = ownActivationCount - activationsBefore
                    result["external_front_changed"] = frontBefore != frontAfter && frontBefore != own && frontAfter != own
                    if ownActivationCount != activationsBefore || NSApp.isActive || frontBefore == own || frontAfter == own {
                        result["ok"] = false; result["error"] = "this test app became active or frontmost during a quiet native step"
                    }
                }
                results.append(["name": name, "result": result])
                emit(["state": "native_step_done", "name": name, "result": result])
                if result["ok"] as? Bool == false, step["required"] as? Bool != false {
                    await snapshot(name + "-failed"); emit(["state": "native_steps_stopped", "after": name]); break
                }
            }
        }
        if quietNativeTest { emit(["state": "quiet_native_final", "own_focus": ownFocusState(), "windows": quietWindowStates()]) }
        emit(["state": "native_loaded", "steps": results, "events": testEvents, "main_frame_loads": mainLoads,
              "isolation": ["support_is_default": supportDirectory().path == defaultSupportDirectory().path, "frame_autosave": window.frameAutosaveName]])
        finishSmoke()
    }
}

if CommandLine.arguments.contains("--self-test") { exit(DesktopSelfTest.run()) }
if smoke && !testModeAllowed() {
    print("{\"state\":\"test_mode_refused\"}"); exit(2)  // 测试模式不得用本用户默认数据目录或未声明的 origin
}
MainActor.assumeIsolated {
    let application = NSApplication.shared
    let delegate = AppDelegate()
    application.delegate = delegate
    application.setActivationPolicy(.regular)
    installOwnActivationProbe()
    application.run()
    _ = delegate
}
