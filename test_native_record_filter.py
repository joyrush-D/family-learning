"""原生错题本与学习进展的筛选只属于当前这个孩子（AC13：按一个孩子的科目、记录日及适用状态找回所存记录）。

用系统 swiftc 编译真实的 WorkspaceView、WorkspaceStore 与 WorkspaceClient（不含 Sources/main.swift）和入口
test_native_record_filter.swift，接本进程起的本机虚构后台：两个虚构孩子各有不同科目的原错题与普通进展。界面挂在不可见的测试
窗口里，与原生安静验收同法（全透明、不接鼠标、移到所有屏幕之外；本进程不激活、不抢前台，不打开 App 或浏览器）；筛选经弹出
菜单与分段控件自身的 target-action 选择，读同一组控件探针。900 与 1440 两种宽度各走一遍：换孩子初见（键盘焦点仍在新清单上）、
同孩三项同时筛选与无交集对照、同孩重读与打开/返回详情不清有效选择、后台读到的范围里已没有的选择被清掉、换日先顶上的缓存旧快照不误清。
只有虚构孩子与记录，不读写家庭资料、不调用产品模型；只证明这段界面状态，实际安装包的 900/1440 验收另做。
"""
import json
import platform
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
SOURCES = HERE / "packaging" / "macos" / "Sources"
TODAY = "2026-11-04"
D1, D2, D3, D4 = "2026-11-02", "2026-11-03", "2026-11-01", "2026-10-30"
CHILDREN = [{"id": "child-a", "name": "示例甲"}, {"id": "child-b", "name": "示例乙"}]


def initial():
    """甲只有数学、英语，乙只有语文、科学；两人都有记录日 D2 与“已订正”，用来核对换孩子时同名的值也不带过去。"""
    return {
        "child-a": [
            dict(id=9101, kind="wrong", subject="数学", day=D1, state="待订正", title="虚构数学错题甲一"),
            dict(id=9102, kind="wrong", subject="数学", day=D2, state="已订正", title="虚构数学错题甲二", attachments=["u-fiction-a2"]),
            dict(id=9103, kind="wrong", subject="英语", day=D1, state="待核", title="虚构英语错题甲"),
            dict(id=9151, kind="progress", subject="数学", day=D1, title="虚构数学进展甲"),
        ],
        "child-b": [
            dict(id=9201, kind="wrong", subject="语文", day=D3, state="待订正", title="虚构语文错题乙一"),
            dict(id=9202, kind="wrong", subject="语文", day=D2, state="已订正", title="虚构语文错题乙二"),
            dict(id=9251, kind="progress", subject="语文", day=D3, title="虚构语文进展乙"),
            dict(id=9252, kind="progress", subject="科学", day=D4, title="虚构科学进展乙"),
        ],
    }


def by_subject(rows):
    """与服务端同一顺序：记录日新到旧、编号大到小，科目按首次出现。"""
    groups = {}
    for r in sorted(rows, key=lambda r: (r["day"], r["id"]), reverse=True):
        groups.setdefault(r["subject"], []).append(r)
    return groups


def saved(r):
    return {"id": r["id"], "day": r["day"], "created": r["day"] + "T19:00:00", "title": r["title"], "subject": r["subject"],
            "note": "题面：" + r["title"], "note_truncated": False, "attachments": r.get("attachments", []), "followup_kind": "",
            "related_record_id": None, "task_id": None, "task_title": None, "state": r["state"], "followups": [], "retry": None}


def entry(r):
    e = {"kind": r["kind"], "record_id": r["id"], "subject": r["subject"], "day": r["day"], "title": r["title"],
         "note": "虚构：" + r["title"], "created": r["day"] + "T19:00:00", "attachments": [], "full_note": ""}
    if r["kind"] == "wrong":
        e.update(state=r["state"], task_id="", task_title="", topics=[], lines=[["原错题", r["day"] + " · " + r["state"]]], next="知识点尚未评估。")
    else:
        e.update(originals=[])
    return e


def day_view(data, child, day):
    rows = data[child]
    wrong = by_subject([r for r in rows if r["kind"] == "wrong"])
    learning = [{"subject": s, "course": [], "evidence": [entry(r) for r in items if r["kind"] == "wrong"],
                 "progress": [entry(r) for r in items if r["kind"] == "progress"]} for s, items in by_subject(rows).items()]
    return {"today": TODAY, "day": day, "child_id": child, "child_name": next(c["name"] for c in CHILDREN if c["id"] == child),
            "children": CHILDREN, "token": "synthetic-only", "groups": [], "closed": [],
            "wrong": [{"subject": s, "items": [saved(r) for r in items]} for s, items in wrong.items()],
            "counts": {"open": 0, "closed": 0, "today": 0},
            "learning": {"subjects": learning, "pack": {"installed": False, "message": "虚构后台没有知识包"}}}


class Backend(BaseHTTPRequestHandler):
    lock = threading.Lock()
    data = initial()
    state = {"delay": 0.0, "day_reads": 0, "posts": 0, "unexpected": []}

    def log_message(self, *args):
        pass

    def reply(self, status, body):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        url, state = urlparse(self.path), Backend.state
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/control":
            with Backend.lock:
                if "reset" in query:
                    Backend.data, state["delay"] = initial(), 0.0
                if "delay" in query:
                    state["delay"] = float(query["delay"])
                if "set_state" in query:  # 同一条原错题在别处被订正（服务端推导的状态变了）
                    rid, value = query["set_state"].split(":", 1)
                    for rows in Backend.data.values():
                        for r in rows:
                            if r["id"] == int(rid):
                                r["state"] = value
                if "add" in query:  # 别处（如手机网页）新记的一条
                    row = dict(id=int(query["id"]), kind=query["kind"], subject=query["subject"], day=query["on"], title=query["title"])
                    if row["kind"] == "wrong":
                        row["state"] = query["state"]
                    Backend.data[query["add"]].append(row)
                if "drop" in query:
                    for child, rows in Backend.data.items():
                        Backend.data[child] = [r for r in rows if r["id"] != int(query["drop"])]
                return self.reply(200, {k: v for k, v in state.items() if k != "unexpected"})
        if url.path == "/api/day":
            with Backend.lock:
                state["day_reads"] += 1
                delay = state["delay"]
                body = day_view(Backend.data, query.get("child_id") or "child-a", query.get("day") or TODAY)
            time.sleep(delay)
            return self.reply(200, body)
        if url.path == "/api/photo-batches":
            return self.reply(200, {"child_id": query.get("child_id", ""), "batches": []})
        with Backend.lock:
            state["unexpected"].append(url.path)
        self.reply(404, {"error": "虚构后台没有这个接口"})

    def do_POST(self):
        with Backend.lock:
            Backend.state["posts"] += 1
        self.reply(403, {"error": "虚构后台不接受写入"})


@unittest.skipUnless(platform.system() == "Darwin" and shutil.which("xcrun"), "需要 macOS 系统 swiftc")
class NativeRecordFilterTests(unittest.TestCase):
    def test_filters_belong_to_the_shown_child_and_match_what_is_listed(self):
        Backend.data = initial()
        Backend.state.update(delay=0.0, day_reads=0, posts=0, unexpected=[])
        server = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        arch = "arm64" if platform.machine() == "arm64" else "x86_64"
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "record-filter"
            build = subprocess.run(
                ["xcrun", "swiftc", "-swift-version", "5", "-parse-as-library", "-target", arch + "-apple-macos13.0",
                 *(str(SOURCES / name) for name in ("DesktopPolicy.swift", "WorkspaceAPI.swift", "Workspace.swift")),
                 str(HERE / "test_native_record_filter.swift"), "-o", str(binary)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(build.returncode, 0, build.stderr[-4000:])
            run = subprocess.run([str(binary), "http://127.0.0.1:%d" % server.server_address[1]], capture_output=True, text=True, timeout=300)
        report = json.loads(run.stdout) if run.stdout.strip().startswith("{") else {}
        print(json.dumps({"failures": report.get("failures"), "steps": len(report.get("steps", [])), "quiet": report.get("quiet"),
                          "day_reads": Backend.state["day_reads"]}, ensure_ascii=False, indent=1))
        self.assertEqual(report.get("failures"), [], run.stdout[-6000:] + run.stderr[-2000:])
        self.assertEqual(run.returncode, 0)
        self.assertEqual(sorted(report.get("widths", [])), [900, 1440])
        quiet = report["quiet"]
        self.assertEqual((quiet["activations"], quiet["active_now"], quiet["own_front_ever"]), (0, False, False))
        self.assertTrue(all(w["alpha"] == 0 and not w["on_any_screen"] and not w["key"] for w in quiet["windows"]), quiet["windows"])
        self.assertEqual(Backend.state["posts"], 0)
        self.assertEqual(Backend.state["unexpected"], [])


if __name__ == "__main__":
    unittest.main()
