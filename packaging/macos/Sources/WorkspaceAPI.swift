// 原生工作台的数据：只解码服务端 GET /api/day 已归类好的一个孩子一天（选哪些、排序、科目、日期角色都在服务端），
// 写入沿用原接口与原守卫（X-Family-Token、request_key 幂等、409 冲突）。只连 DesktopPolicy 的同一本机 origin，不跟随重定向。
import Foundation

struct SchoolReadGap: Decodable, Hashable { let name: String; let status: String }

struct DayFact: Decodable, Hashable {
    let role: String
    let label: String
    let value: String
    let known: Bool
    let state: String?
    let today: Bool?
}

/// 批量照片原错题的具体依据（只读）：当前第几版、原文字属第几版、是否当前与一句短说明；旧记录没有这一项。
struct PhotoBasis: Decodable, Hashable { let batch_id: String; let version: Int; let text_version: Int; let current: Bool; let words: String }

struct SavedRecord: Decodable, Hashable, Identifiable {
    let id: Int
    var photo_basis: PhotoBasis? = nil
    let day: String
    let created: String
    let title: String
    let subject: String
    let note: String
    let note_truncated: Bool
    /// 卡片正文被截到600字时的完整原文（更正表单用，避免截断后整段保存丢字）；较早后台没有。
    var full_note: String? = nil
    /// 已保存的框题范围（服务端同一守卫读回；current 为假时只作历史）。较早后台没有。
    var wrong_region: SavedRegion? = nil
    let attachments: [String]
    let followup_kind: String
    let related_record_id: Int?
    /// 订正/复测当时记下的帮助程度与和原题的关系（原记录字段；较早后台没有就是 nil，空字符串＝未知）。
    var assistance: String? = nil
    var practice_relation: String? = nil
    /// The task this saved record belongs to; a grouped same-affair row can show another member's record.
    let task_id: String?
    /// 错题本：该错题按显式关联指向的同一孩子原作业标题；未关联或较早后台为 nil。
    let task_title: String?
    let state: String?
    let followups: [SavedRecord]?
    let retry: RetryView?
}

/// 已保存的新题再试：后台 family_taxonomy.retry_views 的同一份只读短视图（网页同用）；show_note 时仍显示这条记录原文。
struct RetryView: Decodable, Hashable { let state: String; let lines: [[String]]; let status: String; let show_note: Bool; let next: String; let trace: String }

/// 原消息出处。pending 为 true 的是同一事项尚未采用的待核提醒（附自己的标签、发送时间），只按孩子的来源/消息身份读原件，不带已采用事项编号。
struct Publication: Decodable, Hashable {
    let ref: String; let source_name: String; let sender: String; let task_id: String?
    let pending: Bool?; let label: String?; let time: String?
    var isPendingReminder: Bool { pending == true }
    /// 这条原消息自己的发送时刻（yyyy-MM-dd HH:mm）；未给或为空如实写待核对，不借事项发布时间或另一条的时刻。
    var sentWords: String {
        let t = (time ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? "发送时间待核对" : String(t.prefix(16)).replacingOccurrences(of: "T", with: " ")
    }
}
/// A verified same affair shown as one item; the note states a completion doubt. Older servers omit it.
struct SameAffair: Decodable, Hashable { let state: String; let task_ids: [String]?; let note: String? }

/// 同一份作业已保存的进展，与网页 /api/state 的 task_progress 同一份：反馈、错题、知识点线索（不等于掌握）、独立再试、历史诊断。
struct TaskProgress: Decodable, Hashable { let feedback: Int; let wrong: Int; let wrong_ids: [Int]?; let clues: Int; let retries: Int; let history: Int }

/// 一件事的作业类型（Build 320）：服务端 /api/day 每项的 work，用来给卡片挂类型 chip、给详情底部换主按钮。
/// 字段全部可选：较旧后台没有 work 键时为 nil，界面退回现有行为，不当作解码失败、不猜类型。
struct DayWork: Decodable, Hashable {
    let kind: String?
    let label: String?
    let evidence: String?
    let need_photo: Bool?
}

struct DayItem: Decodable, Hashable, Identifiable {
    let id: String
    let kind: String
    let task_id: String
    let title: String
    let subject: String
    let category: String
    let status: String
    let closed: Bool
    let pending_review: Bool
    let origin: String
    let origin_label: String
    let lines: [String]
    /// 家庭安排（服务端 plan_lines，从老师要求里拆出来的家长自己的计划）。较早后台不带这个键时为 nil，不当作解码失败。
    let plan_lines: [String]?
    /// 后到原文（服务端 follow_ups：更正/补充/取消/提醒，各带发送时间与原文）。较早后台不带这个键时为 nil，不当作解码失败。
    let follow_ups: [DayFollowUp]?
    let complete_words: String
    let facts: [DayFact]
    let today: Bool
    let records: [SavedRecord]
    let wrong: [SavedRecord]
    // 较早的后台没有这些字段时按“未提供”显示，不猜。
    let when: String?
    let publications: [Publication]?
    let published_at: String?
    let publisher: String?
    let progress: TaskProgress?
    let same_affair: SameAffair?
    /// 同一事项在日历里的时段（服务端按 task_id 只并入本孩子当天已列的这一项，不另列不另计）。
    let times: [PlanTime]?
    /// 同一原事项的老师后发通知（服务端 day_view 同一投影）：latest 已显示最新要求与简短变化；review 保旧要求待核。
    let version: ItemVersion?
    /// 作业类型（Build 320，服务端 projection 新加）；较早后台没有这个键时为 nil，不当作解码失败。
    let work: DayWork?
}

struct ItemVersion: Decodable, Hashable { let state: String; let change: String?; let note: String? }
/// 同一事项的后到原文：label=更正/补充/取消/提醒，time=发送时间，text=原文。较早后台没有这个键，按“未提供”处理。
struct DayFollowUp: Decodable, Hashable { let label: String?; let time: String?; let text: String? }
/// 以后课堂/待补范围的事项：发生日完整列出，此前只在“即将/待补”一行提到（服务端同一规则，不另计入当天）。
struct UpcomingItem: Decodable, Hashable { let id: String; let title: String; let subject: String; let day: String; let pending_review: Bool; let change: String? }

/// 所选日的课表与日程：服务端 Store.snapshot 已展开（重复、逐次改动、多时段、课表有效期），取消/完成已排除并计数。
/// 课表节次是原文，不写钟点；排课不代表出勤。较早后台没有这些字段时为 nil，按“未提供”显示。
struct Lesson: Decodable, Hashable { let slot: String; let title: String }
struct LessonTable: Decodable, Hashable, Identifiable { let id: String; let title: String; let source: String; let sessions: [Lesson] }
struct PlanItem: Decodable, Hashable, Identifiable {
    let id: String; let title: String; let start_time: String; let end_time: String; let location: String; let note: String
    let status: String; let source: String; let `repeat`: Bool; let shared: Bool; let task_id: String; let unmerged: String?
    let review: PlanReview?  // a family review: its own plan; review.task_id is provenance only, never joined to the teacher task
    let version: Int?        // a family review's saved version as shown (ordinary plans: absent)
}
/// 家庭复习的原错题关联（服务端只读核对 basis_state：current / basis_changed / missing）。
struct PlanReview: Decodable, Hashable { let child_id: String; let record_id: Int; let topic_id: String; let task_id: String; let basis_state: String? }
struct DaySchedule: Decodable, Hashable { let lessons: [LessonTable]; let plans: [PlanItem]; let cancelled: Int; let completed: Int }
struct PlanTime: Decodable, Hashable { let id: String; let title: String; let start_time: String; let end_time: String }
/// 一周里每天与单日同一口径的数量（服务端同一 day_view 规则）；schedule 为 nil 表示日程读不到，不是 0。
struct WeekDay: Decodable, Hashable { let day: String; let open: Int; let today: Int; let overdue: Int; let closed: Int; let schedule: Int? }

/// 学习进展：孩子表现（原错题、订正、知识点诊断的当前/历史依据、新题再试及帮助/独立）与课程记录分开；只读，不算掌握、不出百分比。
struct LearningTopic: Decodable, Hashable {
    let topic_id: String; let name: String; let known: Bool; let basis: String
    let state: String?  // "linked": the parent linked it, no diagnosis yet; absent or "diagnosed": a saved diagnosis
}
struct LearningEntry: Decodable, Hashable, Identifiable {
    let kind: String; let record_id: Int; let subject: String; let day: String; let title: String; let note: String
    let source: String?; let state: String?; let task_id: String?; let task_title: String?
    let topics: [LearningTopic]?; let lines: [[String]]?; let next: String?; let created: String?
    /// 进展的同一原记录原件（较早后台没有）与超过600字时的完整原话。
    let attachments: [String]?; let originals: [LearningOriginal]?; let full_note: String?
    var id: String { kind + "-\(record_id)" }
}
struct SavedRegion: Decodable, Hashable {
    let upload_id: String; let x: Double; let y: Double; let width: Double; let height: Double
    let natural_width: Int; let natural_height: Int; let current: Bool
}
struct LearningOriginal: Decodable, Hashable { let id: String; let name: String; let mime: String }
struct LearningSubject: Decodable, Hashable { let subject: String; let course: [LearningEntry]; let evidence: [LearningEntry]; let progress: [LearningEntry]? }
struct LearningPack: Decodable, Hashable { let installed: Bool; let message: String }
struct Learning: Decodable, Hashable { let subjects: [LearningSubject]; let pack: LearningPack }

struct ItemGroup: Decodable, Hashable {
    let subject: String; let items: [DayItem]
    /// 同组里日期未写明的行数（服务端 day_view 同一投影）。较早后台没有这个字段时，按每行自己的 when（unknown）计，不按 0 猜成有日期。
    let undated: Int?
    var countWords: String {
        let u = undated ?? items.filter { $0.when == "unknown" }.count, n = items.count - u
        return [n > 0 ? "\(n) 项" : "", u > 0 ? "日期未定 \(u)" : ""].filter { !$0.isEmpty }.joined(separator: " · ")
    }
}
/// 尚无已读行动的学校资料（服务端 day_view 同一 materials）：每科只给条数一行，不算当天要做；原消息与整理状态在网页版学校信息。
struct MaterialItem: Decodable, Hashable { let id: String; let title: String }
struct MaterialGroup: Decodable, Hashable { let subject: String; let items: [MaterialItem] }
struct WrongGroup: Decodable, Hashable { let subject: String; let items: [SavedRecord] }
struct DayChild: Decodable, Hashable, Identifiable { let id: String; let name: String }

struct DayView: Decodable {
    let today: String
    let day: String
    let child_id: String
    let child_name: String?
    let children: [DayChild]
    let token: String
    let source_error: String?
    let school_pending: Int?   // 这个孩子已收到、尚未整理的学校消息条数（与网页清单同一规则）；读不到时缺省，不猜
    let school_read_gaps: [SchoolReadGap]?  // 这个孩子的来源里最近没读成功/待核对的（0 条新消息的成功读取不算）
    let school_unknown: Bool?  // 来源状态本身读不到：如实说无法核对，不当作完整
    let groups: [ItemGroup]
    let closed: [ItemGroup]
    let wrong: [WrongGroup]
    let counts: [String: Int]
    let schedule: DaySchedule?
    let schedule_error: String?
    let week: [WeekDay]?
    let learning: Learning?
    let upcoming: [UpcomingItem]?
    let materials: [MaterialGroup]?
    /// 没有确切日期的行动（服务端 day_view.undated）：同一行、同一编号，按科目放在“日期未定”，不算这一天的数量；较早后台没有时为空。
    let undated: [ItemGroup]?
}

/// 一份原作业的资料，服务端 /api/print/homework/materials 原样：出处（学校消息原件、孩子报来的作业……）与已保存的读取状态
/// （已整理 / 有看不清的地方 / 尚未读清 / 等待整理 / 原件已保存）分开；不从文件名或出处猜“教师答案”等用途。
struct Material: Hashable, Identifiable {
    let id: String
    let name: String
    let origin: String
    let roleLabel: String
    let state: String
    let stateLabel: String
    let summary: String
    let unclear: [String]
    let explanation: String
    var scope = ""          // 服务端按已保存页组算出的范围（共几页、已整理哪几页、哪几页未整理）；图片原件为空
    var missing: [String] = []  // 要求已读到、但执行资源（音频、未附的表）没随附；不当作原件看不清
}

struct MaterialState: Equatable {
    var files: [Material] = []
    var gap = ""        // 服务端说明的尚未读清/不可用原因；空表示没有已知缺口
    var error = ""      // 读取本身失败
    var loaded = false
}

enum PostOutcome {
    case saved([String: Any])
    case refused(status: Int, message: String, code: String)
    case unknown(String)   // 已发出但没拿到回执：保留同一 request_key 与输入，可用同一次提交重试
}

/// 测试模式（--smoke-test）才读的写入故障：按顺序作用于接下来的写入；正常使用从不注入。
var workspaceTestFaults: [String] = []
var workspaceTestPicks: [[URL]?] = []  // 仅 --smoke-test：代替系统选择框交回的文件，nil 为取消
var workspaceTestSelectCalls: [String] = []  // 仅 --smoke-test 诊断：清单选择回调收到的值
var workspaceTestTableChanges: [[Int]] = []  // 仅 --smoke-test 诊断：表格自己的选中行变化

final class WorkspaceClient: NSObject, URLSessionTaskDelegate {
    let origin: ServiceOrigin
    var token = ""
    private var session: URLSession!
    /// 网页版工具同一 WKWebsiteDataStore 的 cookie（App 提供）。原生请求只带这个已核实 origin 的家长登录 cookie，
    /// 密钥只在内存里，不写配置、不进 URL；退出、过期或改密后由服务端照常拒绝（401），这里不另做判断。
    var sessionCookies: (@MainActor () async -> [HTTPCookie])?
    static let sessionCookie = "family_parent_session"

    /// 只认同一 host（不带 Domain 的 host-only cookie）、路径覆盖本服务、https 时必须 Secure、尚未过期的唯一一个家长登录 cookie。
    static func session(_ cookies: [HTTPCookie], for origin: ServiceOrigin, now: Date = Date()) -> HTTPCookie? {
        let path = origin.url.path.isEmpty ? "/" : origin.url.path
        let found = cookies.filter { c in
            c.name == sessionCookie && c.domain.lowercased() == origin.host.lowercased() && path.hasPrefix(c.path)
                && (origin.scheme != "https" || c.isSecure) && (c.expiresDate.map { $0 > now } ?? true)
        }
        return found.count == 1 ? found[0] : nil
    }

    func authorize(_ request: inout URLRequest) async {
        request.httpShouldHandleCookies = false
        guard let read = sessionCookies, let cookie = WorkspaceClient.session(await read(), for: origin) else { return }
        request.setValue(WorkspaceClient.sessionCookie + "=" + cookie.value, forHTTPHeaderField: "Cookie")
    }

    init(origin: ServiceOrigin, ephemeral: Bool) {
        self.origin = origin
        super.init()
        let configuration: URLSessionConfiguration = ephemeral ? .ephemeral : .default
        configuration.timeoutIntervalForRequest = 25  // 口述转写单独用请求级150秒（transcribe），这里不整体放宽
        configuration.requestCachePolicy = .reloadIgnoringLocalCacheData
        session = URLSession(configuration: configuration, delegate: self, delegateQueue: nil)
    }

    // 不跟随任何重定向（例如去登录页）：交给调用方说明“需要登录”，不离开原服务。
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }

    func url(_ path: String, _ query: [String: String] = [:]) -> URL {
        var c = URLComponents(url: origin.url, resolvingAgainstBaseURL: false)!
        c.path = path
        if !query.isEmpty {
            c.queryItems = query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
            c.percentEncodedQuery = c.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")  // a literal + is not a space
        }
        return c.url!
    }

    /// 核对作业深链接（Build 322）：网页端从 `?child_id=<孩子>&day=<日期>&task=<作业>&checkup=1#checkup` 直接打开该事项的
    /// 核对第一步（选照片 → 逐题核对 → 存错题本），不再落到网页版首页。只拼同一个已核实 origin；登录仍是同一 origin 的
    /// 家长 cookie（与「网页版工具」一致，token 不写进 URL）。缺孩子/日期/作业编号时返回 nil，由调用方退回原有落点。
    func checkupURL(child: String, day: String, task: String) -> URL? {
        let child = child.trimmingCharacters(in: .whitespacesAndNewlines)
        let day = day.trimmingCharacters(in: .whitespacesAndNewlines)
        let task = task.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !child.isEmpty, !day.isEmpty, !task.isEmpty,
              var c = URLComponents(url: origin.url, resolvingAgainstBaseURL: false) else { return nil }
        c.queryItems = [URLQueryItem(name: "child_id", value: child),
                        URLQueryItem(name: "day", value: day),
                        URLQueryItem(name: "task", value: task),
                        URLQueryItem(name: "checkup", value: "1")]
        c.fragment = "checkup"
        return c.url
    }

    func message(_ data: Data, _ fallback: String) -> (String, String) {
        let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        return ((object?["error"] as? String) ?? fallback, (object?["code"] as? String) ?? "")
    }

    func get(_ path: String, _ query: [String: String] = [:]) async throws -> Data {
        var request = URLRequest(url: url(path, query))
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        await authorize(&request)
        let (data, response) = try await session.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard origin.matches(response.url), (200..<300).contains(status) else {
            if status == 401 || (300..<400).contains(status) { throw WorkspaceError("需要先登录家庭账号。", login: true) }
            throw WorkspaceError(message(data, "读取失败（\(status)），记录未更改，请重试。").0)
        }
        return data
    }

    func day(child: String, day: String) async throws -> DayView {
        var query: [String: String] = [:]
        if !child.isEmpty { query["child_id"] = child }
        if !day.isEmpty { query["day"] = day }
        let data = try await get("/api/day", query)
        do {
            let view = try JSONDecoder().decode(DayView.self, from: data)
            token = view.token
            return view
        } catch { throw WorkspaceError("清单格式无法读取，请更新后台或重试。") }
    }

    func materials(task: String) async -> MaterialState {
        do {
            let data = try await get("/api/print/homework/materials", ["task_id": task])
            let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
            let files = (object["files"] as? [[String: Any]] ?? []).compactMap { f -> Material? in
                guard let source = f["source"] as? [String: Any], let id = source["id"] as? String else { return nil }
                return Material(id: id, name: f["name"] as? String ?? "原件", origin: f["origin"] as? String ?? "",
                                roleLabel: f["role_label"] as? String ?? "原件（用途未注明）", state: f["state"] as? String ?? "saved",
                                stateLabel: f["label"] as? String ?? "原件已保存", summary: f["summary"] as? String ?? "",
                                unclear: f["unclear"] as? [String] ?? [], explanation: f["explanation"] as? String ?? "",
                                scope: f["scope"] as? String ?? "", missing: f["missing"] as? [String] ?? [])
            }
            var gap = ""
            if let text = object["school_error"] as? String { gap = text }
            else if let dict = object["school_error"] as? [String: Any] { gap = dict["error"] as? String ?? dict["message"] as? String ?? "部分原件尚未读清，请看原件。" }
            return MaterialState(files: files, gap: gap, error: "", loaded: true)
        } catch {
            return MaterialState(files: [], gap: "", error: (error as? WorkspaceError)?.text ?? "资料暂时读不到，请重试。", loaded: true)
        }
    }

    func send(_ request: URLRequest) async -> PostOutcome {
        var request = request
        request.setValue(token, forHTTPHeaderField: "X-Family-Token")
        await authorize(&request)
        let fault = workspaceTestFaults.isEmpty ? "" : workspaceTestFaults.removeFirst()
        if fault == "fail_before_send" { return .refused(status: 0, message: "没有连上后台，这次没有保存；输入已保留，可以重试。", code: "not_sent") }
        do {
            let (data, response) = try await session.data(for: request)
            if fault == "drop_reply" { return .unknown("没有收到保存结果，不确定是否已保存；输入和这次提交标识都保留，可用同一次提交重试。") }
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
            if (200..<300).contains(status) { return .saved(object) }
            let (text, code) = message(data, "没有保存（\(status)）。输入已保留。")
            if code == "csrf_expired", let fresh = object["token"] as? String { token = fresh }
            if status == 401 || (300..<400).contains(status) { return .refused(status: status, message: "需要重新登录：点下面的“登录家庭账号”，在登录窗口登录后回到这里，再点“用同一次提交重试”。输入已保留。", code: "login_required") }
            return .refused(status: status, message: text, code: code)
        } catch {
            let code = (error as? URLError)?.code
            if code == .cannotConnectToHost || code == .cannotFindHost || code == .notConnectedToInternet {
                return .refused(status: 0, message: "没有连上后台，这次没有保存；输入已保留，可以重试。", code: "not_sent")
            }
            return .unknown("没有收到保存结果，不确定是否已保存；输入和这次提交标识都保留，可用同一次提交重试。")
        }
    }

    func post(_ path: String, _ body: [String: Any]) async -> PostOutcome {
        var request = URLRequest(url: url(path))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        return await send(request)
    }

    /// 口述转写：只对已上传的音频原件。服务端ASR最长90秒、WebM转换另可45秒（网页等145秒），只有这一个请求放宽到150秒，
    /// 其他请求仍是会话的25秒。转写没有幂等回执：失败不自动重试，由家长明确再点。
    func transcribe(_ attachment: String) async -> PostOutcome {
        var request = URLRequest(url: url("/api/transcribe"))
        request.httpMethod = "POST"
        request.timeoutInterval = 150
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["attachment": attachment])
        return await send(request)
    }

    /// 读这道题（AC13）：只对已上传的本条照片和家长框出的范围，服务端读一次模型（最长150秒）后只回可改草稿、不写记录。
    /// 只有这个请求放宽到175秒（与网页同），其他请求仍是会话的25秒；没有幂等回执：失败不自动重试，由家长明确再点。
    func readRegion(child: String, attachment: String, region: [String: Any]) async -> PostOutcome {
        var request = URLRequest(url: url("/api/wrong/read"))
        request.httpMethod = "POST"
        request.timeoutInterval = 175
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["child": child, "attachment": attachment, "region": region], options: [.sortedKeys])
        return await send(request)
    }

    /// key：这张照片这次选取的上传标识。回执丢失后用同一标识重传，服务端读回已存的原件，不另存一份；另一次选取用新标识。
    func upload(_ data: Data, name: String, key: String) async -> PostOutcome {
        var request = URLRequest(url: url("/api/upload"))
        request.httpMethod = "POST"
        request.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
        request.setValue(name.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? "photo", forHTTPHeaderField: "X-File-Name")
        request.setValue(key, forHTTPHeaderField: "X-Request-Key")
        request.httpBody = data
        return await send(request)
    }

    func studyVersion(child: String, day: String) async throws -> Int {
        let data = try await get("/api/study", ["child_id": child, "day": day])
        let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        return ((object?["day"] as? [String: Any])?["version"] as? Int) ?? 0
    }
}

struct WorkspaceError: Error { let text: String; let login: Bool; init(_ text: String, login: Bool = false) { self.text = text; self.login = login } }

/// 每次提交一个稳定标识：重试、丢回执后重发都用同一个，服务端据此不重复写。
/// 一条来源消息（GET /api/agent/message 的只读视图）：发布人、时刻、原文、这次读回的附件，和打不开的附件数。
/// scoped：带 task_id 读回且服务端注明只给该事项选用的原件（action_material.scoped）；不带 task_id、较早后台或未注明时为 false。
struct SourceFile: Hashable, Identifiable { let id: String; let name: String }
struct SourceMessage: Equatable {
    let sender: String; let time: String; let text: String; let sourceName: String; let files: [SourceFile]; let unavailable: Int
    var scoped = false
}

extension WorkspaceClient {
    /// Publication.ref 是 message:<来源编号>:<消息编号>；来源编号可含冒号（QQ），只去掉 message: 后按最后一个冒号分开。
    static func messageRef(_ ref: String) -> (source: String, message: String)? {
        guard ref.hasPrefix("message:") else { return nil }
        let rest = ref.dropFirst("message:".count)
        guard let cut = rest.lastIndex(of: ":") else { return nil }
        let source = String(rest[..<cut]), message = String(rest[rest.index(after: cut)...])
        return source.isEmpty || message.isEmpty ? nil : (source, message)
    }

    /// task 非空：服务端核对同一孩子、同一事项且这条原消息属于它（不属于时 403），只给该事项选用的原件。task 为空：同一孩子这条原消息
    /// 自己的全部已保存原件。读回的来源、消息（带事项时还有事项编号，较早后台没有就不核）须与所请求的一致。只读 GET，不写。
    func message(child: String, ref: String, task: String) async throws -> SourceMessage {
        guard let (source, id) = WorkspaceClient.messageRef(ref) else { throw WorkspaceError("这条出处不是一条可打开的学校原消息。") }
        var query = ["child_id": child, "source_id": source, "message_id": id]
        if !task.isEmpty { query["task_id"] = task }
        let data = try await get("/api/agent/message", query)
        guard let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any], let m = o["message"] as? [String: Any],
              o["source_id"] as? String == source, o["message_id"] as? String == id,
              task.isEmpty || ((o["task_id"] as? String).map { $0 == task } ?? true) else { throw WorkspaceError("原消息格式无法读取，请重试。") }
        let files: [SourceFile] = ((o["attachments"] as? [[String: Any]]) ?? []).compactMap { a in
            guard let fid = a["id"] as? String, !fid.isEmpty else { return nil }
            return SourceFile(id: fid, name: (a["name"] as? String) ?? (a["filename"] as? String) ?? fid)
        }
        let time = String(((m["time"] as? String) ?? "").prefix(16)).replacingOccurrences(of: "T", with: " ")
        let scoped = !task.isEmpty && ((o["action_material"] as? [String: Any])?["scoped"] as? Bool) == true
        return SourceMessage(sender: (m["sender"] as? String) ?? "", time: time, text: (m["text"] as? String) ?? "",
                             sourceName: (o["source_name"] as? String) ?? "", files: files,
                             unavailable: ((o["unavailable_attachment_ids"] as? [Any]) ?? []).count, scoped: scoped)
    }
}

func requestKey() -> String { "mac" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased() }

extension SavedRecord {
    /// 原样显示已保存的选择；没有选择就不显示，不推断。
    var evidenceLine: String? {
        let parts = [assistance.flatMap { $0.isEmpty ? nil : "帮助：" + $0 }, practice_relation.flatMap { $0.isEmpty ? nil : "和原题：" + $0 }].compactMap { $0 }
        return parts.isEmpty ? nil : parts.joined(separator: " · ")
    }
}

// MARK: 批量照片（PRD 5.1 M1）：只读 GET /api/photo-batches?child_id= 与 /api/photo-batch?id= 的结果；写入只经 create/append/continue/include。
struct PhotoBatchList: Decodable { let child_id: String; let batches: [PhotoBatch] }
struct PhotoBatch: Decodable, Identifiable {
    let id: String; let child_id: String; let version: Int; let created: String; let state: String
    let pages: [PhotoPage]; let papers: [PhotoPaper]; let pending: [PhotoPending]; let stale: [PhotoStale]
    let progress: PhotoProgress; let can_continue: Bool
}
struct PhotoPage: Decodable { let page_id: String; let upload_id: String; let name: String; let status: String; let reason: String; let duplicate_of: String }
struct PhotoPaperPage: Decodable { let page_id: String; let order: Int; let role: String }
struct PhotoSegmentCoverage: Decodable { let coverage: String; let model_coverage: String }
struct PhotoPaper: Decodable, Identifiable {
    var id: String { paper_id }
    let paper_id: String; let subject: String; let title: String; let note: String; let coverage: String; let checked: Bool
    let counts: [String: Int]; let unlocated: Int; let pages: [PhotoPaperPage]; let unchecked_questions: [String]?
    var based_on_version: Int? = nil
    let segment_coverage: [PhotoSegmentCoverage]?; let questions: [PhotoQuestion]
}
/// 原图题框：0…1000 归一化坐标（左上为原点），按原图实际显示尺寸换算，不按文字猜位置。
struct PhotoBox: Decodable { let x: Int; let y: Int; let w: Int; let h: Int }
struct PhotoFollowup: Decodable { let id: Int; let day: String; let followup_kind: String }
struct PhotoQuestion: Decodable, Identifiable {
    var id: String { key }
    let key: String; let label: String; let state: String; let state_word: String; let question: String
    let student_answer: String; let answer: String; let error_reason: String; let uncertainty: String; let conflict: String
    let page_id: String; let upload_id: String; let box: PhotoBox?; let located: Bool; let record_id: Int?; let chosen: Bool
    let followups: [PhotoFollowup]?
    let current: PhotoCurrent?
}
/// 题卡读回的同一条原错题当前正文；corrected 表示家长更正过（当前），AI原识别只作历史。
struct PhotoCurrent: Decodable { let record_created: String; let question: String?; let student_answer: String?; let corrected: Bool; let signed: String }
struct PhotoPending: Decodable { let page_id: String; let reason: String }
struct PhotoStale: Decodable { let paper_id: String; let subject: String; let title: String; let reason: String }
struct PhotoFailed: Decodable { let id: String; let kind: String; let error: String }
struct PhotoProgress: Decodable { let done: Int; let total: Int; let failed: [PhotoFailed] }

extension PhotoBatch {
    var stateWords: String {
        let words = ["queued": "排队中，后台会自动处理", "running": "正在读取和检查", "needs_attention": "部分步骤未完成"][state] ?? "已完成"
        return state == "done" ? words : words + "（\(progress.done)/\(max(progress.total, 1))步）"
    }
    var papersBySubject: [PhotoPaper] { papers.sorted { $0.subject == $1.subject ? $0.paper_id < $1.paper_id : $0.subject < $1.subject } }
    func number(_ page: String) -> Int { (pages.firstIndex { $0.page_id == page } ?? -1) + 1 }
    /// 待补的页、同一张照片与依据已变的卷：短句，按导入的第几张说。
    var waitNotes: [String] {
        var out: [String] = []
        for p in pages where p.status == "unreadable" || p.status == "unsupported" { out.append("第\(number(p.page_id))张：\(p.reason)") }
        for p in pending { out.append("第\(number(p.page_id))张：\(p.reason)") }
        for p in pages where p.status == "duplicate" { out.append("第\(number(p.page_id))张与第\(number(p.duplicate_of))张是同一张照片，只读一次") }
        for s in stale { out.append(s.subject + " " + s.title + "：" + s.reason) }
        return out
    }
}

extension PhotoPaper {
    var shownQuestions: [PhotoQuestion] { questions.filter { $0.state != "correct" } }
    var summary: String {
        var parts = ["\(pages.count)页"]
        if checked { parts.append("AI判错\(counts["wrong"] ?? 0)处 · 疑似\(counts["suspected"] ?? 0)处 · 未判定\(counts["unknown"] ?? 0)题") }
        else if note.isEmpty { parts.append("检查中") }
        if unlocated > 0 { parts.append("\(unlocated)处未定位") }
        if let gaps = unchecked_questions, !gaps.isEmpty { parts.append("\(gaps.count)题未检查") }
        return parts.joined(separator: " · ")
    }
    var coverageLines: [String] {
        ([note, coverage] + (segment_coverage ?? []).map { $0.model_coverage.isEmpty ? "" : "检查说明（模型自述，未核）：" + $0.model_coverage }).filter { !$0.isEmpty }
    }
}
