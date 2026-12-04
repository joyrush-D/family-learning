"""原生“记一笔·读这道题”（AC13）的无界面检查：读取请求与草稿并入规则和网页一致。

用系统 swiftc 编译真实的 WorkspaceClient.readRegion、WrongAddSheet.regionBody 与 RegionReadMerge（不含 Sources/main.swift，
不创建 NSApplication、窗口或浏览器），对本进程起的本机虚构后台发两次读取：一次固定假回执，一次拒绝。另用一张 Exif 方向 6 竖存的
虚构 JPEG 核对：照 WrongAddSheet.picked() 取 NSBitmapImageRep 像素宽高，框所记的是按方向显示的宽高（后台据此在本机转正裁片）。
没有任何实际产品模型或家庭资料；可见界面（按钮、两栏、放大图）须另在独立测试 Mac 上验收，本检查不能代替。
"""
import json
import platform
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = HERE / 'packaging' / 'macos' / 'Sources'
PHOTO, SIDEWAYS = 'a' * 32, 'b' * 32
CONTRACT = r'''import AppKit
import Foundation
@main struct RegionReadContract {
 @MainActor static func main() async {
  let client = WorkspaceClient(origin: ServiceOrigin.parse(CommandLine.arguments[1])!, ephemeral: true)
  var checks: [String: Bool] = [:]
  let body = WrongAddSheet.regionBody(CGRect(x: 0.1, y: 0.2, width: 0.5, height: 0.4), CGSize(width: 200, height: 100))
  checks["region_body"] = (body["natural_width"] as? Int) == 200 && (body["natural_height"] as? Int) == 100 && (body["x"] as? Double) == 0.1
  let out = await client.readRegion(child: "示例甲", attachment: "''' + PHOTO + r'''", region: body)
  guard case .saved(let reply) = out else { print("{\"saved\": false}"); exit(1) }
  checks["same_photo"] = reply["attachment"] as? String == "''' + PHOTO + r'''"
  // 空栏填入；批改痕迹不进两栏
  let fresh = RegionReadMerge.merge(reply, text: "", answer: "  ", unknown: "")
  checks["fills_empty"] = fresh?.text == "5＋2" && fresh?.answer == "3" && fresh?.hold == [:] && fresh?.applied == true && fresh?.unknown == ""
  checks["marks_apart"] = fresh?.marks == "算式旁有红叉" && !((fresh?.text ?? "") + (fresh?.answer ?? "")).contains("红叉")
  // 家长已写的题面不覆盖，另放待替换；空着的原答照常填入
  let typed = RegionReadMerge.merge(reply, text: "家长写的题面", answer: "", unknown: "")
  checks["keeps_typed"] = typed?.text == "家长写的题面" && typed?.answer == "3" && typed?.hold == ["text": "5＋2"] && typed?.note.contains("没有被覆盖") == true
  // 看不清：□ 与原因只在“看不清原因”空着时填入（保存即待核）；家长已写的原因不改
  let unclear: [String: Any] = ["question": ["text": "5□2", "unclear": "运算符被笔画盖住"], "answer": ["text": "3", "unclear": ""], "marks": ""]
  let pending = RegionReadMerge.merge(unclear, text: "", answer: "", unknown: "")
  checks["unclear_pending"] = pending?.text == "5□2" && pending?.unknown == "题面：运算符被笔画盖住" && pending?.note.contains("待核") == true
  checks["unclear_keeps_reason"] = RegionReadMerge.merge(unclear, text: "", answer: "", unknown: "家长写的原因")?.unknown == "家长写的原因"
  // 回执字段不对就整份不用
  checks["malformed_refused"] = RegionReadMerge.merge(["question": ["text": "1"], "answer": ["text": "2", "unclear": ""], "marks": ""], text: "", answer: "", unknown: "") == nil
  // 服务端拒绝（未调用模型）：原样给出原因，不当作读到
  let refused = await client.readRegion(child: "示例甲", attachment: "''' + SIDEWAYS + r'''", region: body)
  if case .refused(let status, let message, let code) = refused { checks["refused_kept"] = status == 409 && code == "wrong_read_unverified" && message.contains("方向") }
  else { checks["refused_kept"] = false }
  // 竖存（文件 320×480、Exif 6）的虚构照片：与 WrongAddSheet.picked() 同取 NSBitmapImageRep 的像素宽高，显示的 NSImage 也是横向
  let rotated = try! Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[2]))
  if let rep = NSBitmapImageRep(data: rotated), let image = NSImage(data: rotated) {
    let turned = WrongAddSheet.regionBody(CGRect(x: 0.5, y: 0.25, width: 0.3, height: 0.4), CGSize(width: rep.pixelsWide, height: rep.pixelsHigh))
    checks["rotated_display_size"] = (turned["natural_width"] as? Int) == 480 && (turned["natural_height"] as? Int) == 320
      && image.size == CGSize(width: 480, height: 320)
  } else { checks["rotated_display_size"] = false }
  let data = try! JSONSerialization.data(withJSONObject: checks, options: [.sortedKeys])
  print(String(data: data, encoding: .utf8)!)
  exit(checks.values.allSatisfy { $0 } ? 0 : 1)
 }
}
'''


class Fixture(BaseHTTPRequestHandler):
    posts = []

    def log_message(self, *args):
        pass

    def reply(self, status, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        Fixture.posts.append(dict(path=self.path, body=body))
        if body.get('attachment') == SIDEWAYS:
            return self.reply(409, {'error': '这张照片带拍摄方向标记，按框读取可能读到别处，没有读取', 'code': 'wrong_read_unverified'})
        return self.reply(200, {'ok': True, 'attachment': body.get('attachment'), 'region': body.get('region'),
                                'question': {'text': '5＋2', 'unclear': ''}, 'answer': {'text': '3', 'unclear': ''}, 'marks': '算式旁有红叉'})


@unittest.skipUnless(shutil.which('xcrun'), '需要 macOS 系统 swiftc')
class NativeRegionReadTests(unittest.TestCase):
    def test_native_read_sends_one_request_and_merges_like_the_web(self):
        Fixture.posts = []
        server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        arch = 'arm64' if platform.machine() == 'arm64' else 'x86_64'
        import test_wrong_region_read as region
        if not region.HAS_SIPS:
            self.skipTest('需要 /usr/bin/sips 生成虚构 JPEG')
        width, height, pixel = region.stored(region.phone, 480, 320, 6)
        rotated = region.with_app1(region.sips_jpeg(region.png_rgb(width, height, pixel)), region.EXIF_APP1(6))
        with tempfile.TemporaryDirectory(prefix='synthetic-native-read-') as tmp:
            contract, binary = Path(tmp) / 'contract.swift', Path(tmp) / 'region-read'
            contract.write_text(CONTRACT)
            (Path(tmp) / 'rotated.jpg').write_bytes(rotated)
            build = subprocess.run(
                ['xcrun', 'swiftc', '-swift-version', '5', '-parse-as-library', '-target', arch + '-apple-macos13.0',
                 *(str(SOURCES / name) for name in ('DesktopPolicy.swift', 'WorkspaceAPI.swift', 'Workspace.swift')),
                 str(contract), '-o', str(binary)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(build.returncode, 0, build.stderr[-4000:])
            run = subprocess.run([str(binary), 'http://127.0.0.1:%d' % server.server_address[1], str(Path(tmp) / 'rotated.jpg')],
                                 capture_output=True, text=True, timeout=120)
        print(run.stdout)
        checks = json.loads(run.stdout) if run.stdout.strip().startswith('{') else {}
        self.assertTrue(checks and all(checks.values()), run.stdout[-4000:] + run.stderr[-2000:])
        self.assertEqual(run.returncode, 0)
        self.assertEqual([p['path'] for p in Fixture.posts], ['/api/wrong/read', '/api/wrong/read'])
        self.assertEqual(set(Fixture.posts[0]['body']), {'child', 'attachment', 'region'})
        self.assertEqual(Fixture.posts[0]['body']['region'],
                         dict(x=0.1, y=0.2, width=0.5, height=0.4, natural_width=200, natural_height=100))


if __name__ == '__main__':
    unittest.main()
