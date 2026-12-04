// 原生错题本与学习进展的筛选只属于当前这个孩子：由 test_native_record_filter.py 编译真实的 WorkspaceView、WorkspaceStore 与
// WorkspaceClient 后运行（不含 Sources/main.swift）。界面挂在不可见的测试窗口里，与原生安静验收 presentTestWindow 同法：全透明、
// 不接鼠标、移到所有屏幕之外，只 orderBack；本进程不激活、不抢前台，不打开 App 或浏览器。筛选经弹出菜单与分段控件自身的
// target-action 选择（与隐藏流程的 select 步骤同法），读同一组控件探针；换孩子、换日、打开/返回详情都走工作台原有方法
// （与顶栏、周条、列表选中和“返回清单”按钮所调的同一个）。只连本进程测试起的本机虚构后台，只有虚构孩子与记录；
// 只证明这段界面状态，不能代替实际安装包的 900/1440 验收。
import AppKit
import SwiftUI

var quietActivations = 0

@MainActor final class Harness {
    let base: String
    let width: CGFloat
    let store: WorkspaceStore
    let window: NSWindow
    var failures: [String] = []
    var log: [[String: Any]] = []
    var frontSeen: Set<Int32> = []

    init(base: String, width: CGFloat) {
        self.base = base; self.width = width
        store = WorkspaceStore(client: WorkspaceClient(origin: ServiceOrigin.parse(base)!, ephemeral: true))
        store.confirmDiscard = { _ in false }
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 1400), styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.alphaValue = 0
        window.ignoresMouseEvents = true
        let all = NSScreen.screens.map(\.frame).reduce(NSRect.zero) { $0.union($1) }
        window.setFrameOrigin(NSPoint(x: all.maxX + 4000, y: all.maxY + 4000))
        window.contentView = NSHostingView(rootView: WorkspaceView(store: store))
        window.orderBack(nil)
    }

    func expect(_ ok: Bool, _ what: String) { if !ok { failures.append("\(Int(width)) " + what) } }

    func control(_ query: [String: String]) async {
        var c = URLComponents(string: base + "/control")!
        c.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) }
        _ = try? await URLSession.shared.data(from: c.url!)
    }

    func render() async {
        for _ in 0..<3 {
            try? await Task.sleep(nanoseconds: 100_000_000)
            window.contentView?.layoutSubtreeIfNeeded()
            window.displayIfNeeded()
        }
        if let front = NSWorkspace.shared.frontmostApplication?.processIdentifier { frontSeen.insert(front) }
    }

    /// 等这次切换/重读触发的读取结束（工作台读完都会调 onLoaded），不靠固定等待。
    func settle(_ what: String, _ action: () -> Void) async {
        var done = false
        store.onLoaded = { done = true }
        action()
        for _ in 0..<200 where !done { try? await Task.sleep(nanoseconds: 50_000_000) }
        store.onLoaded = {}
        expect(done, what + "：等到这次读取结束")
        await render()
    }

    func text(_ id: String) -> String? { TestTargets.live(id)?.1 }

    /// 探针所在位置的真实 AppKit 控件（与隐藏流程同法：在探针的范围里找）。
    func control<T: NSControl>(_ id: String, _ type: T.Type) -> T? {
        guard let (anchor, _) = TestTargets.live(id), let content = anchor.window?.contentView else { return nil }
        let frame = anchor.convert(anchor.bounds, to: nil)
        var found: T?
        func walk(_ v: NSView) {
            if found != nil { return }
            if let c = v as? T, !c.isHiddenOrHasHiddenAncestor, c.convert(c.bounds, to: nil).intersects(frame) { found = c; return }
            v.subviews.forEach(walk)
        }
        walk(content)
        return found
    }

    /// 经弹出菜单自身的菜单项动作选择（不弹系统菜单、不写 SwiftUI 绑定）。
    func pick(_ id: String, _ title: String) async {
        guard let b = control(id, NSPopUpButton.self), let i = b.itemTitles.firstIndex(of: title) else {
            expect(false, "\(id) 没有可选的“\(title)”（现有 \(control(id, NSPopUpButton.self)?.itemTitles ?? [])）"); return
        }
        b.menu?.performActionForItem(at: i)
        await render()
        expect(control(id, NSPopUpButton.self)?.titleOfSelectedItem == title, "\(id) 选中“\(title)”")
    }

    /// 分段控件：按控件自身的分段标签设为选中，并经控件自身 target-action 发出（与点选同一动作）。
    func segment(_ id: String, _ label: String) async {
        guard let seg = control(id, NSSegmentedControl.self),
              let index = (0..<seg.segmentCount).first(where: { seg.label(forSegment: $0) == label }) else { expect(false, "\(id) 没有分段“\(label)”"); return }
        seg.selectedSegment = index
        _ = seg.sendAction(seg.action, to: seg.target)
        await render()
    }

    func items(_ id: String) -> [String] { control(id, NSPopUpButton.self)?.itemTitles ?? [] }

    /// 清单所在的系统表格（错题本、学习进展各只有这一张）。
    func table() -> NSTableView? {
        var found: NSTableView?
        func walk(_ v: NSView) { if found != nil { return }; if let t = v as? NSTableView { found = t; return }; v.subviews.forEach(walk) }
        if let content = window.contentView { walk(content) }
        return found
    }

    /// 换孩子会按孩子重建清单：键盘焦点原在清单上时，换完仍在新清单的表格上（上下键照旧选行），不落回窗口。
    func switchKeepingFocus(_ what: String, to child: String) async {
        let before = table()
        expect(before.map { window.makeFirstResponder($0) } == true && window.firstResponder === before, what + "：换前键盘焦点在清单上")
        await settle(what) { store.change(child: child) }
        let after = table()
        expect(after != nil && window.firstResponder === after, what + "：换后键盘焦点在新清单的表格上（\(window.firstResponder.map { String(describing: type(of: $0)) } ?? "nil")）")
    }

    /// 弹出菜单此刻显示的值（显示“全部…”即空）；同时核对探针读到的就是它。
    func shown(_ name: String, _ id: String, all: String) -> String {
        guard let b = control(id, NSPopUpButton.self) else { expect(text(id) == nil, name + "：\(id) 没有弹出菜单时也没有探针"); return "" }
        let title = b.titleOfSelectedItem ?? "", value = title == all ? "" : title
        expect(text(id) == value, name + "：\(id) 探针“\(text(id) ?? "nil")”与弹出菜单显示“\(title)”一致")
        return value
    }

    func live(_ pattern: String) -> [Int] {
        let re = try! NSRegularExpression(pattern: pattern)
        return TestTargets.anchors.keys.compactMap { key -> Int? in
            guard TestTargets.live(key) != nil, let m = re.firstMatch(in: key, range: NSRange(key.startIndex..., in: key)),
                  let r = Range(m.range(at: 1), in: key) else { return nil }
            return Int(key[r])
        }.sorted()
    }

    /// 错题本：三项弹出菜单显示的值就是实际筛选——按读到的这个孩子的记录与所显示的三项独立算出应列的错题，与实际列出的逐条相同。
    @discardableResult
    func wrong(_ name: String, rows want: [Int]? = nil, filters wantFilters: [String]? = nil) -> [Int] {
        let subject = shown(name, "wrong-filter-subject", all: "全部科目"), day = shown(name, "wrong-filter-day", all: "全部日期"),
            state = shown(name, "wrong-filter-state", all: "全部状态")
        let expected = store.wrongGroups.filter { subject.isEmpty || $0.subject == subject }.flatMap(\.items)
            .filter { (day.isEmpty || $0.day == day) && (state.isEmpty || ($0.state ?? "待订正") == state) }.map(\.id).sorted()
        let rows = live("^wrong-row-(\\d+)$")
        expect(store.mode == .wrong, name + "：在错题本")
        expect(rows == expected, name + "：列出的错题 \(rows) 与所显示的筛选应列的 \(expected) 一致")
        let empty = text("wrong-filter-empty") != nil
        expect(empty == (expected.isEmpty && !store.wrongGroups.isEmpty), name + "：“没有符合筛选的错题”只在确实没有符合的时候出现（\(empty)）")
        if let want { expect(rows == want.sorted(), name + "：应列 \(want.sorted())，实际 \(rows)") }
        if let wantFilters { expect([subject, day, state] == wantFilters, name + "：筛选应为 \(wantFilters)，实际 \([subject, day, state])") }
        log.append(["step": name, "mode": "wrong", "child": store.childID, "day": store.day, "current": store.current.map { $0.child_id + " " + $0.day } ?? "",
                    "filters": [subject, day, state], "rows": rows, "empty_hint": empty,
                    "options": ["subject": items("wrong-filter-subject"), "day": items("wrong-filter-day"), "state": items("wrong-filter-state")]])
        return rows
    }

    /// 学习进展：科目、记录日弹出菜单显示的值与分段所选就是实际筛选；原错题卡与普通进展卡逐条核对。
    func learning(_ name: String, evidence wantE: [Int]? = nil, progress wantP: [Int]? = nil, filters wantF: [String]? = nil) {
        let subject = shown(name, "learning-filter-subject", all: "全部科目"), day = shown(name, "learning-day-filter", all: "全部日期")
        let filter = text("learning-filter") ?? ""
        let subjects = (store.current?.learning?.subjects ?? []).filter { subject.isEmpty || $0.subject == subject }
        func state(_ s: String?) -> Bool {
            switch filter {
            case "todo": return s == "待订正"
            case "pending": return s == "待核"
            case "notwrong": return s == "不算错"
            case "done": return s == "已订正" || s == "已复测"
            case "progress": return false
            default: return true
            }
        }
        let e = subjects.flatMap(\.evidence).filter { (day.isEmpty || $0.day == day) && state($0.state) }.map(\.record_id).sorted()
        let p = filter == "all" || filter == "progress" ? subjects.flatMap { $0.progress ?? [] }.filter { day.isEmpty || $0.day == day }.map(\.record_id).sorted() : []
        let liveE = live("^learning-(\\d+)$"), liveP = live("^progress-(\\d+)$")
        expect(store.mode == .learning, name + "：在学习进展")
        expect(liveE == e, name + "：列出的原错题 \(liveE) 与所显示的筛选应列的 \(e) 一致")
        expect(liveP == p, name + "：列出的普通进展 \(liveP) 与所显示的筛选应列的 \(p) 一致")
        if let wantE { expect(liveE == wantE.sorted(), name + "：原错题应列 \(wantE.sorted())，实际 \(liveE)") }
        if let wantP { expect(liveP == wantP.sorted(), name + "：普通进展应列 \(wantP.sorted())，实际 \(liveP)") }
        if let wantF { expect([subject, day, filter] == wantF, name + "：筛选应为 \(wantF)，实际 \([subject, day, filter])") }
        log.append(["step": name, "mode": "learning", "child": store.childID, "day": store.day, "current": store.current.map { $0.child_id + " " + $0.day } ?? "",
                    "filters": [subject, day, filter], "evidence": liveE, "progress": liveP,
                    "options": ["subject": items("learning-filter-subject"), "day": items("learning-day-filter")]])
    }

    func childShown(_ name: String, _ id: String, _ display: String) {
        let t = text("child-" + id) ?? ""
        expect(store.childID == id && store.current?.child_id == id && t == display + " 当前", name + "：顶栏当前孩子是\(display)（\(t)）")
    }

    func close() -> [String: Any] {
        let all = NSScreen.screens.map(\.frame).reduce(NSRect.zero) { $0.union($1) }
        let state: [String: Any] = ["width": Int(width), "alpha": Double(window.alphaValue), "ignores_mouse": window.ignoresMouseEvents,
                                    "on_any_screen": window.frame.intersects(all), "key": window.isKeyWindow, "main": window.isMainWindow]
        window.contentView = nil
        window.orderOut(nil)
        return state
    }
}

@main struct NativeRecordFilterCheck {
    @MainActor static func main() async {
        let base = CommandLine.arguments[1]
        let today = "2026-11-04", next = "2026-11-05", d1 = "2026-11-02", d2 = "2026-11-03", d3 = "2026-11-01", d4 = "2026-10-30"
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)  // 不进程坞、不占菜单栏；本检查从不调用 activate
        NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in quietActivations += 1 }
        let own = ProcessInfo.processInfo.processIdentifier
        let frontBefore = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? -1
        TestTargets.enabled = true
        var failures: [String] = [], steps: [[String: Any]] = [], windows: [[String: Any]] = [], fronts: Set<Int32> = []

        for width in [CGFloat(900), 1440] {
            let h = Harness(base: base, width: width)
            await h.control(["reset": "1"])
            await h.settle("首次读取") { Task { await h.store.load() } }
            h.childShown("首次", "child-a", "示例甲")
            h.store.mode = .wrong
            await h.render()

            // 1 甲：三项各自可选、同时生效。
            h.wrong("甲初见", rows: [9101, 9102, 9103], filters: ["", "", ""])
            h.expect(h.items("wrong-filter-subject") == ["全部科目", "数学", "英语"], "甲的科目选项只有甲的科目")
            await h.pick("wrong-filter-subject", "数学"); await h.pick("wrong-filter-day", d1); await h.pick("wrong-filter-state", "待订正")
            h.wrong("甲选数学、记录日与待订正", rows: [9101], filters: ["数学", d1, "待订正"])

            // 2 换到乙（同顶栏按钮所调 change(child:)）：乙原有的语文错题初见就在，三项都是“全部”，选项只有乙自己的。
            await h.switchKeepingFocus("换到乙", to: "child-b")
            h.childShown("换到乙", "child-b", "示例乙")
            h.wrong("乙初见（不沿用甲的条件）", rows: [9201, 9202], filters: ["", "", ""])
            h.expect(h.items("wrong-filter-subject") == ["全部科目", "语文"] && h.items("wrong-filter-day") == ["全部日期", d2, d3],
                     "乙的科目与记录日选项只取乙自己的记录：\(h.items("wrong-filter-subject")) \(h.items("wrong-filter-day"))")

            // 3 同一孩子在自己的范围里选三项互斥：如实显示没有符合的，不为通过而取消筛选；同孩重读不清有效选择。
            await h.pick("wrong-filter-subject", "语文"); await h.pick("wrong-filter-day", d3); await h.pick("wrong-filter-state", "已订正")
            h.wrong("乙三项互斥", rows: [], filters: ["语文", d3, "已订正"])
            h.expect(h.text("wrong-filter-empty") != nil, "乙三项互斥时显示“没有符合筛选的错题”")
            await h.settle("乙同孩重读") { Task { await h.store.load() } }
            h.wrong("乙同孩重读后", rows: [], filters: ["语文", d3, "已订正"])
            await h.pick("wrong-filter-state", "待订正")
            h.wrong("乙语文、D3、待订正", rows: [9201], filters: ["语文", d3, "待订正"])

            // 4 打开详情再返回（列表选中与“返回清单”所调的同一方法）：同一孩子不重建，所选条件照旧。
            h.store.record = 9201
            await h.render()
            h.expect(h.text("wrong-detail-9201") != nil, "打开乙的这道原错题详情")
            h.expect((h.text("master-pane") ?? "").contains(width < 1100 ? "layout=page" : "layout=split"), "详情布局 \(h.text("master-pane") ?? "")")
            h.wrong("乙打开详情时", rows: [9201], filters: ["语文", d3, "待订正"])
            h.store.closeRecord()
            await h.render()
            h.wrong("乙返回清单后", rows: [9201], filters: ["语文", d3, "待订正"])

            // 5 换回甲：甲从“全部”开始；原图入口照旧。再选两项乙也有的值（记录日 D2、已订正），换到乙时也不带过去。
            await h.settle("换回甲") { h.store.change(child: "child-a") }
            h.childShown("换回甲", "child-a", "示例甲")
            h.wrong("甲重开", rows: [9101, 9102, 9103], filters: ["", "", ""])
            await h.pick("wrong-filter-day", d2); await h.pick("wrong-filter-state", "已订正")
            h.wrong("甲选 D2、已订正", rows: [9102], filters: ["", d2, "已订正"])
            h.store.record = 9102
            await h.render()
            h.expect(h.text("record-original-9102-0") != nil, "甲这道错题的原图入口仍在详情里")
            h.store.closeRecord()
            await h.render()
            await h.settle("再换到乙") { h.store.change(child: "child-b") }
            h.wrong("乙再次初见（两项值乙也有，仍不带过来）", rows: [9201, 9202], filters: ["", "", ""])

            // 6 同孩：后台读到的范围里已没有的选择被清掉（如那道错题已在别处订正，不再有“待订正”），弹出菜单与列表都回到“全部”。
            await h.pick("wrong-filter-state", "待订正")
            h.wrong("乙选待订正", rows: [9201], filters: ["", "", "待订正"])
            await h.control(["set_state": "9201:已订正"])
            await h.settle("乙读到订正后的记录") { Task { await h.store.load() } }
            h.wrong("乙已没有待订正", rows: [9201, 9202], filters: ["", "", ""])
            h.expect(!h.items("wrong-filter-state").contains("待订正"), "乙的状态选项已没有待订正")

            // 7 同一轮刷新：换日时先顶上的是缓存里的旧快照（其中还没有刚在别处记的科学错题），后台读回的新范围里有——
            //   旧快照期间弹出菜单与列表一致按“全部”，读回后所选科学仍在、只列这一道，不被旧快照误清。
            await h.settle("乙读下一天") { h.store.change(day: next) }
            await h.settle("乙回到这一天") { h.store.change(day: today) }
            await h.control(["add": "child-b", "id": "9203", "kind": "wrong", "subject": "科学", "on": d1, "state": "待订正", "title": "虚构科学错题乙"])
            await h.settle("乙读到新记的科学错题") { Task { await h.store.load() } }
            await h.pick("wrong-filter-subject", "科学")
            h.wrong("乙选科学", rows: [9203], filters: ["科学", "", ""])
            await h.control(["delay": "1.5"])
            var fresh = false
            h.store.onLoaded = { fresh = true }
            h.store.change(day: next)
            await h.render()
            h.expect(!fresh && h.store.day == next && h.store.current?.day == next, "换日后先顶上的是缓存里下一天的旧快照（读回还没到）")
            h.wrong("缓存旧快照期间", filters: ["", "", ""])
            for _ in 0..<100 where !fresh { try? await Task.sleep(nanoseconds: 50_000_000) }
            h.store.onLoaded = {}
            h.expect(fresh, "下一天的读回到达")
            await h.render()
            h.wrong("读回新范围后", rows: [9203], filters: ["科学", "", ""])
            await h.control(["delay": "0"])

            // 8 学习进展：同一套孩子范围。先回到原始虚构记录。
            await h.control(["reset": "1"])
            await h.settle("乙回到这一天（原始记录）") { h.store.change(day: today) }
            h.store.mode = .learning
            await h.render()
            h.learning("乙学习进展初见", evidence: [9201, 9202], progress: [9251, 9252], filters: ["", "", "all"])
            h.expect(h.items("learning-filter-subject") == ["全部科目", "语文", "科学"] && h.items("learning-day-filter") == ["全部日期", d2, d3, d4],
                     "乙的学习进展选项只取乙自己的记录：\(h.items("learning-filter-subject")) \(h.items("learning-day-filter"))")
            await h.pick("learning-filter-subject", "科学")
            h.learning("乙普通进展只看科学", evidence: [], progress: [9252], filters: ["科学", "", "all"])
            await h.pick("learning-day-filter", d4)
            h.learning("乙科学与记录日 D4", evidence: [], progress: [9252], filters: ["科学", d4, "all"])
            await h.pick("learning-day-filter", d3)
            h.learning("乙科学与 D3 互斥", evidence: [], progress: [], filters: ["科学", d3, "all"])
            await h.segment("learning-filter", "进展")
            h.learning("乙只看进展", evidence: [], progress: [], filters: ["科学", d3, "progress"])
            await h.switchKeepingFocus("学习进展换到甲", to: "child-a")
            h.childShown("学习进展换到甲", "child-a", "示例甲")
            h.learning("甲学习进展初见（不沿用乙的三项）", evidence: [9101, 9102, 9103], progress: [9151], filters: ["", "", "all"])
            h.expect(h.items("learning-filter-subject") == ["全部科目", "数学", "英语"] && h.items("learning-day-filter") == ["全部日期", d2, d1],
                     "甲的学习进展选项只取甲自己的记录：\(h.items("learning-filter-subject")) \(h.items("learning-day-filter"))")
            await h.pick("learning-filter-subject", "数学"); await h.pick("learning-day-filter", d1)
            h.learning("甲数学与 D1", evidence: [9101], progress: [9151], filters: ["数学", d1, "all"])
            await h.settle("学习进展再换到乙") { h.store.change(child: "child-b") }
            h.learning("乙学习进展再次初见", evidence: [9201, 9202], progress: [9251, 9252], filters: ["", "", "all"])

            // 9 学习进展同孩：读到的范围里已没有的科目被清掉；缓存旧快照期间不误清刚记的科目。
            await h.pick("learning-filter-subject", "科学")
            await h.control(["drop": "9252"])
            await h.settle("乙读到科学进展已移走") { Task { await h.store.load() } }
            h.learning("乙已没有科学", evidence: [9201, 9202], progress: [9251], filters: ["", "", "all"])
            await h.settle("乙读下一天（学习进展）") { h.store.change(day: next) }
            await h.settle("乙回到这一天（学习进展）") { h.store.change(day: today) }
            await h.control(["add": "child-b", "id": "9253", "kind": "progress", "subject": "美术", "on": d4, "title": "虚构美术进展乙"])
            await h.settle("乙读到新记的美术进展") { Task { await h.store.load() } }
            await h.pick("learning-filter-subject", "美术")
            h.learning("乙选美术", evidence: [], progress: [9253], filters: ["美术", "", "all"])
            await h.control(["delay": "1.5"])
            fresh = false
            h.store.onLoaded = { fresh = true }
            h.store.change(day: next)
            await h.render()
            h.expect(!fresh && h.store.current?.day == next, "学习进展换日后先顶上的是缓存旧快照")
            h.learning("学习进展缓存旧快照期间", filters: ["", "", "all"])
            for _ in 0..<100 where !fresh { try? await Task.sleep(nanoseconds: 50_000_000) }
            h.store.onLoaded = {}
            await h.render()
            h.learning("学习进展读回新范围后", evidence: [], progress: [9253], filters: ["美术", "", "all"])
            await h.control(["delay": "0"])

            // 10 从学习进展看原错题（原 showRecord）：回到错题本同一编号，列表与详情都有它。
            await h.pick("learning-filter-subject", "语文")
            h.store.showRecord(9201)
            await h.render()
            h.expect(h.store.record == 9201 && h.text("wrong-detail-9201") != nil, "看原错题回到错题本同一道")
            h.wrong("看原错题后的错题本", filters: ["", "", ""])
            h.expect(h.live("^wrong-row-(\\d+)$").contains(9201), "错题本列出这道原错题")

            failures += h.failures; steps += h.log; fronts.formUnion(h.frontSeen)
            windows.append(h.close())
        }

        let quiet: [String: Any] = ["own_pid": Int(own), "front_before": Int(frontBefore), "front_seen": fronts.map { Int($0) }.sorted(),
                                    "own_front_ever": fronts.contains(own), "activations": quietActivations, "active_now": app.isActive,
                                    "activation_policy": app.activationPolicy() == .accessory ? "accessory" : "other", "windows": windows]
        if quietActivations > 0 || app.isActive || fronts.contains(own) { failures.append("本检查进程曾被激活或成为前台") }
        for w in windows where (w["alpha"] as? Double) != 0 || (w["on_any_screen"] as? Bool) != false || (w["key"] as? Bool) != false {
            failures.append("测试窗口应全透明、在所有屏幕之外、不成为 key：\(w)")
        }
        let report: [String: Any] = ["failures": failures, "steps": steps, "quiet": quiet, "widths": windows.compactMap { $0["width"] }]
        let data = try! JSONSerialization.data(withJSONObject: report, options: [.prettyPrinted, .sortedKeys])
        print(String(data: data, encoding: .utf8)!)
        exit(failures.isEmpty ? 0 : 1)
    }
}
