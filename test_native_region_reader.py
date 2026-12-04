"""原生“读这道题”的选择与读取身份（AC13）：无界面检查迟到回执不串入新框、新照片或换回的孩子。

用系统 swiftc 编译真实的 RegionReader、WorkspaceStore（含真实换孩子 change(child:)）、WorkspaceClient、uploadPhotos 与
RegionReadMerge（不含 Sources/main.swift，不创建 NSApplication、窗口或浏览器），对本进程起的本机虚构后台逐步操作：后台按到达次序
扣住每一次读取与指定的一次上传，由检查程序逐个放行，迟到顺序因此确定。只有虚构孩子、程序生成的小图和固定假回执，不调用任何
实际产品模型、不读家庭资料。只证明这段状态代码；按钮、两栏与放大图的可见界面须另在独立测试 Mac 上验收。
"""
import hashlib
import importlib.util
import json
import platform
import shutil
import struct
import subprocess
import tempfile
import threading
import unittest
import zlib
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
SOURCES = HERE / 'packaging' / 'macos' / 'Sources'
_spec = importlib.util.spec_from_file_location('synthetic_native_context_backend', str(HERE / 'test_native_context.py'))
context = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(context)


def png(width, height):
    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body) & 0xffffffff)
    raw = b''.join(b'\x00' + b'\x80\x80\x80' * width for _ in range(height))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


CONTRACT = r'''import AppKit
import Foundation

@MainActor final class Draft {
    var text = "", answer = "", unknown = ""
    var fields: (text: String, answer: String, unknown: String) { (text: text, answer: answer, unknown: unknown) }
    func apply(_ m: RegionReadMerge) { text = m.text; answer = m.answer; unknown = m.unknown }
    func clear() { text = ""; answer = ""; unknown = "" }
}

@main struct RegionReaderContract {
 @MainActor static func main() async {
  let client = WorkspaceClient(origin: ServiceOrigin.parse(CommandLine.arguments[1])!, ephemeral: true)
  let photo = URL(fileURLWithPath: CommandLine.arguments[2])
  let store = WorkspaceStore(client: client)
  await store.load()
  let reader = RegionReader(), draft = Draft()
  let bytes = try! Data(contentsOf: photo), px = CGSize(width: 8, height: 6)
  let A = CGRect(x: 0.1, y: 0.1, width: 0.5, height: 0.5), B = CGRect(x: 0.3, y: 0.2, width: 0.6, height: 0.7)
  var checks: [String: Bool] = [:]
  func status() async -> [String: Int] {
    guard let d = try? await client.get("/__fixture/status"), let o = try? JSONSerialization.jsonObject(with: d) as? [String: Int] else { return [:] }
    return o
  }
  func until(_ key: String, _ n: Int) async -> Bool {
    for _ in 0..<1500 { if (await status())[key] ?? -1 >= n { return true }; try? await Task.sleep(nanoseconds: 10_000_000) }
    return false
  }
  func control(_ path: String) async { _ = try? await client.get("/__fixture/" + path) }
  func start(_ region: CGRect) -> Task<Void, Never> {
    Task { await reader.read(store: store, photo: photo, region: region, pixels: px, fields: { draft.fields }, apply: { draft.apply($0) }) }
  }
  checks["0_loaded_child_1"] = store.childID == "child-1"

  // 1 正常返回与同一原件：选图、框 A、读一次；同一次选图再读与保存都复用同一编号，不再上传
  reader.picked(photo, data: bytes, store: store); reader.framed()
  let t1 = start(A)
  checks["1_waiting_is_current"] = await until("reads", 1) && reader.reading(store)
  await control("release/1"); await t1.value
  checks["1_normal_applied"] = draft.text == "R1" && draft.answer == "A1" && reader.active == nil && reader.note.contains("已读出草稿")
  checks["1_one_upload"] = (await status())["uploads"] == 1
  let t2 = start(A)
  _ = await until("reads", 2); await control("release/2"); await t2.value
  checks["1_retry_reuses_original_and_keeps_text"] = (await status())["uploads"] == 1 && draft.text == "R1" && reader.hold == ["text": "R2", "answer": "A2"]
  let firstOriginal = reader.original
  let save1 = await reader.upload(pick: reader.picks, client: client)
  let s1 = await status()
  checks["1_save_reuses_original"] = save1.stop == nil && save1.id != nil && save1.id == firstOriginal?.id && s1["uploads"] == 1

  // 2 A→B→A：读 A 未回时换 B 再读，又回到几何相同的 A 再读；旧 A、旧 B 的回执都不并入，也不清新 A 的等待
  draft.clear(); reader.framed()
  let t3 = start(A); _ = await until("reads", 3)
  let ticket3 = reader.active
  reader.framed()
  checks["2_change_invalidates_at_once"] = !reader.reading(store) && reader.active == nil
  let t4 = start(B); _ = await until("reads", 4)
  reader.framed()
  let t5 = start(A); _ = await until("reads", 5)
  let ticket5 = reader.active
  draft.answer = "家长写的原答"  // 读取等待中家长自己写了原答：这是家长的文字，不是识别草稿
  await control("release/3"); await t3.value
  checks["2_old_a_rejected_new_wait_kept"] = draft.text == "" && draft.answer == "家长写的原答" && ticket5 != nil && ticket5 != ticket3
    && reader.active == ticket5 && reader.reading(store)
  await control("release/4"); await t4.value
  checks["2_old_b_rejected_new_wait_kept"] = draft.text == "" && draft.answer == "家长写的原答" && reader.active == ticket5 && reader.reading(store)
  await control("release/5"); await t5.value
  // 当前回执只填空着的题面；家长写的原答不覆盖，读到的原答另放“用读到的替换”
  checks["2_new_a_fills_empty_keeps_parent_text"] = draft.text == "R5" && draft.answer == "家长写的原答" && reader.hold == ["answer": "A5"] && reader.active == nil
  checks["2_same_original"] = (await status())["uploads"] == 1 && reader.original == firstOriginal

  // 3a 同一路径、同一字节重新选图：读取未回时重新选图并框同一几何，旧回执作废；新选图是另一份原件（新标识，上传一次）
  draft.clear()
  let t6 = start(A); _ = await until("reads", 6)
  reader.picked(photo, data: bytes, store: store)
  checks["3_repick_invalidates_at_once"] = !reader.reading(store) && reader.original?.id == nil && reader.original?.key != firstOriginal?.key
  reader.framed()
  let t7 = start(A); _ = await until("reads", 7)
  await control("release/6"); await t6.value
  checks["3_repick_old_rejected"] = draft.text == "" && reader.reading(store)
  await control("release/7"); await t7.value
  let s3 = await status()
  checks["3_repick_new_applied"] = draft.text == "R7" && s3["uploads"] == 2

  // 3b 同一路径、字节已变：上一选图的上传被扣住时又重新选图；扣住的旧上传回来后不写进当前选图，也不再发读取
  draft.clear()
  let bytes2 = bytes + Data([0x01]), bytes3 = bytes + Data([0x02])
  await control("hold-upload")
  reader.picked(photo, data: bytes2, store: store); reader.framed()
  let t8 = start(A)
  _ = await until("uploads_arrived", 3)
  reader.picked(photo, data: bytes3, store: store); reader.framed()
  let t9 = start(A); _ = await until("reads", 8)
  let current = reader.original
  await control("release-upload"); await t8.value
  let s4 = await status()
  checks["3_stale_upload_not_written"] = current?.id != nil && reader.original == current && s4["reads"] == 8 && reader.reading(store)
  await control("release/8"); await t9.value
  checks["3_changed_bytes_applied"] = draft.text == "R8"
  let save2 = await reader.upload(pick: reader.picks, client: client)
  let s5 = await status()
  checks["3_save_reuses_current_original"] = save2.id == current?.id && s5["uploads"] == 4

  // 4 换孩子（真实 WorkspaceStore.change）：读取未回时换到另一孩子又换回，旧回执不并入；换过孩子后这次选图不再读
  draft.clear(); reader.framed()
  let t10 = start(A); _ = await until("reads", 9)
  store.change(child: "child-2")
  checks["4_switch_invalidates_at_once"] = store.childID == "child-2" && !reader.reading(store)
  store.change(child: "child-1")
  checks["4_back_still_invalid"] = store.childID == "child-1" && !reader.reading(store)
  await control("release/9"); await t10.value
  checks["4_receipt_rejected"] = draft.text == "" && draft.answer == "" && reader.active == nil
  await reader.read(store: store, photo: photo, region: A, pixels: px, fields: { draft.fields }, apply: { draft.apply($0) })
  checks["4_no_read_across_child_rounds"] = (await status())["reads"] == 9 && draft.text == ""
  reader.picked(photo, data: bytes, store: store); reader.framed()
  let t11 = start(A); _ = await until("reads", 10); await control("release/10"); await t11.value
  checks["4_new_pick_reads_for_this_child"] = draft.text == "R10"

  // 5 失败：上传失败不读、读取失败不重试，都只给提示；明确再点才重试（同一标识）；换框、重新选图都不自动读
  draft.clear(); reader.picked(photo, data: bytes, store: store); reader.framed()
  await control("fail-upload")
  let beforeFail = await status()
  await reader.read(store: store, photo: photo, region: A, pixels: px, fields: { draft.fields }, apply: { draft.apply($0) })
  let afterFail = await status()
  checks["5_upload_failure_no_read"] = afterFail["reads"] == beforeFail["reads"] && reader.active == nil && reader.note.contains("原图没有保存成功") && draft.text == ""
  let t12 = start(A); _ = await until("reads", 11); await control("release/11"); await t12.value
  checks["5_explicit_retry_after_upload_failure"] = draft.text == "R11"
  draft.clear()
  await control("fail-read")
  await reader.read(store: store, photo: photo, region: A, pixels: px, fields: { draft.fields }, apply: { draft.apply($0) })
  checks["5_read_failure_once_no_retry"] = (await status())["reads"] == 12 && reader.note.contains("不会自动重试") && draft.text == "" && reader.active == nil
  reader.framed(); reader.picked(photo, data: bytes, store: store); reader.framed()
  try? await Task.sleep(nanoseconds: 300_000_000)
  checks["5_selection_never_reads"] = (await status())["reads"] == 12

  let data = try! JSONSerialization.data(withJSONObject: checks, options: [.sortedKeys])
  print(String(data: data, encoding: .utf8)!)
  exit(checks.values.allSatisfy { $0 } ? 0 : 1)
 }
}
'''


class Fixture(context.Backend):
    """/api/day 沿用 test_native_context 的虚构两孩一日；另收上传与读取：按标识存原件（同标识同字节读回同一编号），
    每次读取按到达次序扣住，由 /__fixture/release/<n> 放行，回执题面 R<n>、原答 A<n>。"""
    lock = threading.Lock()
    data = {}

    @classmethod
    def reset(cls):
        cls.data = dict(uploads=[], reads=[], keys={}, gates={}, hold_next_upload=False, held_upload=None, fail_upload=0, fail_read=0)

    def gate(self, n):
        with Fixture.lock:
            return Fixture.data['gates'].setdefault(n, threading.Event())

    def do_GET(self):
        path, data = urlparse(self.path).path, Fixture.data
        if path == '/__fixture/status':
            with Fixture.lock:
                return self.reply(200, dict(reads=len(data['reads']), uploads_arrived=len(data['uploads']),
                                            uploads=sum(1 for u in data['uploads'] if u['stored'])))
        if path.startswith('/__fixture/release/'):
            self.gate(int(path.rsplit('/', 1)[1])).set()
            return self.reply(200, {'ok': True})
        if path == '/__fixture/hold-upload':
            data['hold_next_upload'] = True
            return self.reply(200, {'ok': True})
        if path == '/__fixture/release-upload':
            data['held_upload'].set()
            return self.reply(200, {'ok': True})
        if path in ('/__fixture/fail-upload', '/__fixture/fail-read'):
            data[path.rsplit('/', 1)[1].replace('-', '_')] += 1
            return self.reply(200, {'ok': True})
        return super().do_GET()

    def do_POST(self):
        path, data = urlparse(self.path).path, Fixture.data
        raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        if path == '/api/upload':
            key, name = self.headers.get('X-Request-Key', ''), unquote(self.headers.get('X-File-Name', ''))
            entry = dict(key=key, name=name, sha=hashlib.sha256(raw).hexdigest(), stored=False, id='')
            with Fixture.lock:
                data['uploads'].append(entry)
                held = threading.Event() if data['hold_next_upload'] else None
                if held:
                    data['hold_next_upload'], data['held_upload'] = False, held
                failing = data['fail_upload'] > 0
                if failing:
                    data['fail_upload'] -= 1
            if held:
                held.wait(20)
            if failing:
                return self.reply(500, {'error': '虚构：原件暂时没存上'})
            with Fixture.lock:
                known = data['keys'].get(key)
                if known and (known['sha'], known['name']) != (entry['sha'], entry['name']):
                    return self.reply(409, {'error': '虚构：这个上传标识已对应另一份文件', 'code': 'upload_key_conflict'})
                if not known:
                    known = data['keys'][key] = dict(id='u%02d' % (len(data['keys']) + 1), sha=entry['sha'], name=name)
                entry.update(stored=True, id=known['id'])
            return self.reply(200, {'ok': True, 'attachment': {'id': known['id'], 'name': name}})
        if path == '/api/wrong/read':
            body = json.loads(raw or b'{}')
            with Fixture.lock:
                data['reads'].append(body)
                n = len(data['reads'])
                failing = data['fail_read'] > 0
                if failing:
                    data['fail_read'] -= 1
            if failing:
                return self.reply(503, {'error': '虚构：读取暂时失败', 'code': 'wrong_read_failed'})
            self.gate(n).wait(20)
            return self.reply(200, {'ok': True, 'attachment': body.get('attachment'), 'region': body.get('region'),
                                    'question': {'text': 'R%d' % n, 'unclear': ''}, 'answer': {'text': 'A%d' % n, 'unclear': ''}, 'marks': ''})
        return super().do_POST()


@unittest.skipUnless(shutil.which('xcrun'), '需要 macOS 系统 swiftc')
class NativeRegionReaderTests(unittest.TestCase):
    def test_late_receipts_never_reach_a_new_box_photo_or_child(self):
        Fixture.reset()
        server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        arch = 'arm64' if platform.machine() == 'arm64' else 'x86_64'
        with tempfile.TemporaryDirectory(prefix='synthetic-native-reader-') as tmp:
            contract, binary, photo = Path(tmp) / 'contract.swift', Path(tmp) / 'region-reader', Path(tmp) / '虚构题图.png'
            contract.write_text(CONTRACT)
            original = png(8, 6)
            photo.write_bytes(original)
            build = subprocess.run(
                ['xcrun', 'swiftc', '-swift-version', '5', '-parse-as-library', '-target', arch + '-apple-macos13.0',
                 *(str(SOURCES / name) for name in ('DesktopPolicy.swift', 'WorkspaceAPI.swift', 'Workspace.swift')),
                 str(contract), '-o', str(binary)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(build.returncode, 0, build.stderr[-4000:])
            run = subprocess.run([str(binary), 'http://127.0.0.1:%d' % server.server_address[1], str(photo)],
                                 capture_output=True, text=True, timeout=180)
        print(run.stdout)
        checks = json.loads(run.stdout) if run.stdout.strip().startswith('{') else {}
        self.assertTrue(checks and all(checks.values()), run.stdout[-4000:] + run.stderr[-2000:])
        self.assertEqual(run.returncode, 0)
        uploads, reads = Fixture.data['uploads'], Fixture.data['reads']
        sha = lambda b: hashlib.sha256(b).hexdigest()
        # 每次选图一个上传标识；失败后明确重试沿用同一标识；上传的是选图时读到的字节（不是重读文件）
        self.assertEqual([u['sha'] for u in uploads], [sha(original), sha(original), sha(original + b'\x01'), sha(original + b'\x02'),
                                                       sha(original), sha(original), sha(original)])
        keys = [u['key'] for u in uploads]
        self.assertEqual(len(set(keys)), 6, keys)
        self.assertEqual(keys[5], keys[6], 'an explicit retry after a failed upload keeps the same key')
        self.assertEqual([u['stored'] for u in uploads], [True, True, True, True, True, False, True])
        ids = {u['key']: u['id'] for u in uploads if u['stored']}
        first, second, held, changed = ids[keys[0]], ids[keys[1]], ids[keys[2]], ids[keys[3]]
        attachments = [r['attachment'] for r in reads]
        self.assertEqual(attachments[:6], [first] * 6, 'one pick: every read and the save reuse the same original')
        self.assertEqual(attachments[6], second)
        self.assertEqual(attachments[7:9], [changed, changed])
        self.assertNotIn(held, attachments, 'the stale held upload never led to a read')
        self.assertEqual(reads[3]['region']['x'], 0.3)
        self.assertTrue(all(r['region']['x'] == 0.1 for i, r in enumerate(reads) if i != 3))
        self.assertEqual({r['child'] for r in reads}, {'示例甲'})


if __name__ == '__main__':
    unittest.main()
