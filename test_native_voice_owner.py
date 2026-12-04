"""原生“记错题 / 记一笔进展”的口述归属（AC13）无界面检查：原音只交回录它的那一张表单。

用系统 swiftc 编译真实的 VoiceCapture（Workspace.swift，含 WorkspaceAPI.swift、DesktopPolicy.swift；不含 Sources/main.swift，
不创建 NSApplication 或窗口），换上假的录音设备：授权状态与授权回执、“录”出的虚构小文件和系统结束回执都由检查程序决定，
不申请也不打开麦克风，不调用任何模型或服务；临时文件只写进检查程序自己的空目录（不碰系统临时目录）。逐步核对：
- 授权还没回、正在录、到上限后结束回执还没交回、点了停止还在等结束回执，都算 busy（表单不能保存、只有录音也算未保存）；
- 放弃、关闭、取消或换下一段后，迟到的授权不开麦克风，迟到的结束回执不交回；表单已关、还没走到 onDisappear 时到的结束回执
  也不交回，并删掉那一段临时文件（家长选的音频不动），之后新开的表单照常；
- 录没录成只看这一段的结束回执，不看文件在不在：家长点停止与到 3 分钟上限读同一个结果。已报的没录成（回执还排在主线程）
  不被停止时的“录成”盖掉；停止时设备没当场回就等，回“录成”才交回一次；一直不回最多等 grace 秒，按没确认录成处理；
- 没授权、没开始或没录成仍可手填，不自动转写；表单离开时删掉本表单录的临时文件，不动家长选的音频。
假设备的“停止时当场回 / 停止之后才回 / 一直不回”三种都核：SDK 头文件只写明录满或被 stop 停下都回
audioRecorderDidFinishRecording，没写明回在 stop 之内还是之后、在哪个线程；真实 AVAudioRecorder 实际走哪一种，本检查不能证明。
另核 WrongAddSheet 把 voice.busy 接进“能否保存 / 有无未保存”、保存入口与表单离开（源码结构核对）。
只证明这段状态代码与接线；按钮、提示与真实麦克风/系统授权须另在独立测试 Mac 上验收，本检查不能代替。
"""
import json
import platform
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = HERE / 'packaging' / 'macos' / 'Sources'

CONTRACT = r'''import AppKit
import AVFoundation
import Foundation

/// 假的一段录音：停止和真实 AVAudioRecorder 一样也回系统结束回执（录满或被停止都回 audioRecorderDidFinishRecording）。
/// echo 是停止时当场回的结果；nil 表示当场不回，由检查程序稍后回（停止之后才到）或一直不回。
final class FakeTake: VoiceTake {
    let url: URL
    let limit: TimeInterval
    let ended: @Sendable (Bool) -> Void
    var stops = 0
    var echo: Bool? = true
    init(url: URL, limit: TimeInterval, ended: @escaping @Sendable (Bool) -> Void) { self.url = url; self.limit = limit; self.ended = ended }
    func stop() { stops += 1; if let echo { ended(echo) } }
}

/// 假麦克风：不碰系统设备。“录”只写一个虚构小文件；refuse 时像真实设备那样可能已留下文件却没开始。
final class FakeVoice: VoiceDevice {
    var status = AVAuthorizationStatus.notDetermined
    var refuse = false
    var replies: [@Sendable (Bool) -> Void] = []
    var tried: [URL] = []
    var takes: [FakeTake] = []
    func authorization() -> AVAuthorizationStatus { status }
    func requestAccess(_ reply: @escaping @Sendable (Bool) -> Void) { replies.append(reply) }
    func record(to url: URL, limit: TimeInterval, ended: @escaping @Sendable (Bool) -> Void) -> VoiceTake? {
        tried.append(url)
        try? Data("虚构口述".utf8).write(to: url)
        if refuse { return nil }
        let take = FakeTake(url: url, limit: limit, ended: ended)
        takes.append(take)
        return take
    }
}

/// 一张表单：开着与否（表单离开前 live 为假），以及交回给它的录音。
@MainActor final class VoiceForm {
    var open = true
    var got: [URL] = []
    let voice: VoiceCapture
    init(_ device: FakeVoice, grace: TimeInterval = 5) {
        voice = VoiceCapture(device: device, grace: grace, folder: spool)
        voice.live = { [weak self] in self?.open ?? false }
        voice.finished = { [weak self] url in self?.got.append(url) }
    }
    /// 家长明确放弃或保存后关闭：表单先关，再离开（onDisappear → discard）。
    func close() { open = false; voice.discard() }
}

func exists(_ url: URL) -> Bool { FileManager.default.fileExists(atPath: url.path) }
/// 检查程序给的空目录：本表单录的临时文件都放这里，不碰系统临时目录。
let spool = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)

@main struct VoiceOwnerContract {
 @MainActor static func main() async {
  var checks: [String: Bool] = [:]
  /// 让系统回执跳回主线程的那一步走完。
  func settle() async { for _ in 0..<5 { await Task.yield() }; try? await Task.sleep(nanoseconds: 30_000_000); for _ in 0..<5 { await Task.yield() } }
  // 0 测试模式（可见验收）照旧不请求麦克风
  let dev0 = FakeVoice(), f0 = VoiceForm(dev0)
  TestTargets.enabled = true; f0.voice.toggle(); TestTargets.enabled = false
  checks["0_test_mode_never_asks"] = dev0.replies.isEmpty && dev0.takes.isEmpty && !f0.voice.busy && f0.voice.note.contains("测试模式")

  // 1 等授权：算 busy；家长明确放弃后，迟到的“允许”不开麦克风、不交回
  let dev1 = FakeVoice(), f1 = VoiceForm(dev1)
  f1.voice.toggle()
  checks["1_asking_is_busy"] = f1.voice.phase == .asking && f1.voice.busy && dev1.replies.count == 1 && dev1.takes.isEmpty
  f1.close()
  dev1.replies[0](true); await settle()
  checks["1_late_grant_after_discard_never_records"] = dev1.tried.isEmpty && !f1.voice.busy && f1.got.isEmpty

  // 2 表单已关、还没走到 discard（关闭到离开之间）：迟到的“允许”也不开麦克风
  let dev2 = FakeVoice(), f2 = VoiceForm(dev2)
  f2.voice.toggle(); f2.open = false
  dev2.replies[0](true); await settle()
  checks["2_late_grant_while_closing_never_records"] = dev2.tried.isEmpty && !f2.voice.busy && f2.got.isEmpty
  f2.voice.discard()

  // 3 等授权时点“停止录音”就是不录了；再点录音重新请求：先回的旧回执不算，只认新的那次
  let dev3 = FakeVoice(), f3 = VoiceForm(dev3)
  f3.voice.toggle(); f3.voice.toggle()
  checks["3_cancel_while_asking"] = f3.voice.phase == .idle && !f3.voice.busy && f3.voice.note.contains("没有开始录音")
  f3.voice.toggle()
  checks["3_asks_again"] = f3.voice.phase == .asking && dev3.replies.count == 2
  dev3.replies[0](true); await settle()
  checks["3_cancelled_grant_ignored"] = dev3.tried.isEmpty && f3.voice.phase == .asking
  dev3.replies[1](true); await settle()
  checks["3_current_grant_records"] = dev3.takes.count == 1 && f3.voice.phase == .recording
  f3.close()

  // 4 没授权：回到手填，不录、不转写；已拒绝的不再请求
  let dev4 = FakeVoice(), f4 = VoiceForm(dev4)
  f4.voice.toggle(); dev4.replies[0](false); await settle()
  checks["4_denied_back_to_manual"] = !f4.voice.busy && dev4.tried.isEmpty && f4.got.isEmpty && f4.voice.note.contains("没有麦克风权限")
  dev4.status = .denied; f4.voice.toggle()
  checks["4_denied_never_asks_again"] = dev4.replies.count == 1 && !f4.voice.busy && f4.voice.note.contains("系统设置")

  // 5 已授权、家长点停止：设备停止时当场回“录成”，就当场交回本表单一次（最长仍是3分钟）；排着的那次回执不再交第二次
  let dev5 = FakeVoice(), f5 = VoiceForm(dev5)
  dev5.status = .authorized; f5.voice.toggle()
  checks["5_recording_is_busy"] = f5.voice.phase == .recording && f5.voice.busy && dev5.replies.isEmpty && dev5.takes.count == 1 && dev5.takes[0].limit == 180
  checks["5_recording_in_form_folder"] = dev5.takes[0].url.deletingLastPathComponent().path == spool.path && dev5.takes[0].url.lastPathComponent.hasPrefix("口述-")
  f5.voice.toggle()
  checks["5_stop_hands_over_now"] = f5.got == [dev5.takes[0].url] && !f5.voice.busy && dev5.takes[0].stops == 1 && f5.voice.note.contains("已录好")
  await settle()
  checks["5_stop_echo_ignored"] = f5.got.count == 1 && exists(dev5.takes[0].url)

  // 6 到上限：系统结束回执交回同一张表单，不必点停止；回执还没回到主线程时仍 busy（等交回：不能保存，关闭先问）
  let dev6 = FakeVoice(), f6 = VoiceForm(dev6)
  dev6.status = .authorized; f6.voice.toggle()
  dev6.takes[0].ended(true)
  checks["6_waiting_handover_still_busy"] = f6.voice.busy && f6.got.isEmpty
  await settle()
  checks["6_limit_hands_back_to_same_form"] = f6.got == [dev6.takes[0].url] && !f6.voice.busy && dev6.takes[0].stops == 0
    && f6.voice.note.contains("自动结束") && exists(dev6.takes[0].url)

  // 7 正在录时家长明确放弃：停掉、删掉临时文件；迟到的结束回执不交回
  let dev7 = FakeVoice(), f7 = VoiceForm(dev7)
  dev7.status = .authorized; f7.voice.toggle()
  f7.close()
  checks["7_discard_stops_and_deletes"] = dev7.takes[0].stops == 1 && !exists(dev7.takes[0].url) && !f7.voice.busy
  dev7.takes[0].ended(true); await settle()
  checks["7_late_end_after_discard_ignored"] = f7.got.isEmpty

  // 8 同一表单录第二段替换：第一段的迟到结束回执不碰正在录的第二段；离开时两段临时文件都删，家长选的音频不动
  let dev8 = FakeVoice(), f8 = VoiceForm(dev8)
  let picked = spool.appendingPathComponent("家长选的虚构音频.m4a")
  try? Data("虚构".utf8).write(to: picked)
  dev8.status = .authorized; f8.voice.toggle(); f8.voice.toggle(); f8.voice.toggle()
  dev8.takes[0].ended(true); await settle()
  checks["8_old_take_end_ignored"] = f8.voice.phase == .recording && f8.got == [dev8.takes[0].url]
  dev8.takes[1].ended(true); await settle()
  checks["8_second_take_replaces_in_order"] = f8.got == [dev8.takes[0].url, dev8.takes[1].url] && !f8.voice.busy
  f8.close()
  checks["8_discard_deletes_own_recordings_only"] = !exists(dev8.takes[0].url) && !exists(dev8.takes[1].url) && exists(picked)

  // 9 没能开始、没录成：回到手填，不交回，不留临时文件
  let dev9 = FakeVoice(), f9 = VoiceForm(dev9)
  dev9.status = .authorized; dev9.refuse = true; f9.voice.toggle()
  checks["9_start_failure_back_to_manual"] = !f9.voice.busy && f9.got.isEmpty && f9.voice.note.contains("没有开始") && dev9.tried.count == 1 && !exists(dev9.tried[0])
  dev9.refuse = false; f9.voice.toggle(); dev9.takes[0].ended(false); await settle()
  checks["9_failed_take_not_handed_over"] = f9.got.isEmpty && !f9.voice.busy && !exists(dev9.takes[0].url) && f9.voice.note.contains("没有录成")

  // 10 边缘点击：没在录时的停止不做事；到上限的回执已发出、家长同时点停止：只交回一次
  let dev10 = FakeVoice(), f10 = VoiceForm(dev10)
  dev10.status = .authorized; f10.voice.stop()
  checks["10_stray_stop_noop"] = dev10.tried.isEmpty && !f10.voice.busy && f10.got.isEmpty
  f10.voice.toggle(); dev10.takes[0].ended(true); f10.voice.toggle(); await settle()
  checks["10_stop_racing_limit_hands_over_once"] = f10.got == [dev10.takes[0].url] && !f10.voice.busy && dev10.takes[0].stops == 1

  // 11 上一张表单放弃后，它那段录音的迟到回执不会进下一张表单；下一张只收到自己的
  let devA = FakeVoice(), fa = VoiceForm(devA)
  devA.status = .authorized; fa.voice.toggle(); fa.close()
  let fb = VoiceForm(devA)
  fb.voice.toggle()
  devA.takes[0].ended(true); await settle()
  checks["11_previous_form_end_never_reaches_next"] = fa.got.isEmpty && fb.got.isEmpty && fb.voice.phase == .recording
  fb.voice.toggle()
  checks["11_next_form_gets_only_its_own"] = fb.got == [devA.takes[1].url] && fa.got.isEmpty

  // 12 设备先报没录成（编码出错一类：未成的文件还在），回执已排进主线程、还没跑；几乎同时家长点停止，停止当场又回“录成”：
  //    已报的没录成不被盖掉——不交回、删掉这段临时文件；排着的回执随后也不再交回
  let dev12 = FakeVoice(), f12 = VoiceForm(dev12)
  dev12.status = .authorized; f12.voice.toggle()
  dev12.takes[0].ended(false)
  checks["12_failure_queued_file_left"] = f12.voice.phase == .recording && exists(dev12.takes[0].url) && f12.got.isEmpty
  f12.voice.toggle()
  checks["12_stop_keeps_reported_failure"] = f12.got.isEmpty && !f12.voice.busy && dev12.takes[0].stops == 1
    && !exists(dev12.takes[0].url) && f12.voice.note.contains("没有录成")
  await settle()
  checks["12_queued_receipts_change_nothing"] = f12.got.isEmpty && !f12.voice.busy && f12.voice.note.contains("没有录成")

  // 13 停止时设备没当场回（回执在停止之后才到）：等结束仍 busy（不能保存；再点不再停）；之后回“录成”交回一次，回“没录成”不交回
  let dev13 = FakeVoice(), f13 = VoiceForm(dev13)
  dev13.status = .authorized; f13.voice.toggle(); dev13.takes[0].echo = nil
  f13.voice.toggle()
  checks["13_stop_waits_for_end_receipt"] = f13.voice.phase == .ending && f13.voice.busy && f13.got.isEmpty && dev13.takes[0].stops == 1
  f13.voice.toggle(); await settle()
  checks["13_click_while_ending_noop"] = f13.voice.phase == .ending && dev13.takes[0].stops == 1 && f13.got.isEmpty
  dev13.takes[0].ended(true); await settle()
  checks["13_late_success_hands_over_once"] = f13.got == [dev13.takes[0].url] && !f13.voice.busy && f13.voice.note.contains("已录好")
  dev13.takes[0].ended(true); await settle()
  f13.voice.toggle(); dev13.takes[1].echo = nil; f13.voice.toggle()
  dev13.takes[1].ended(false); await settle()
  checks["13_late_failure_not_handed_over"] = f13.got == [dev13.takes[0].url] && !f13.voice.busy && !exists(dev13.takes[1].url)
    && exists(dev13.takes[0].url) && f13.voice.note.contains("没有录成")
  f13.voice.toggle(); dev13.takes[2].echo = false; f13.voice.toggle()
  checks["13_stop_reporting_failure_not_handed_over"] = f13.got == [dev13.takes[0].url] && !f13.voice.busy && !exists(dev13.takes[2].url)

  // 14 停止后设备一直不回：最多等 grace 秒，按没确认录成处理（不交回、删临时文件、可再录）；过了上限才到的回执不再交回
  let dev14 = FakeVoice(), f14 = VoiceForm(dev14, grace: 0.05)
  dev14.status = .authorized; f14.voice.toggle(); dev14.takes[0].echo = nil
  f14.voice.toggle()
  checks["14_waiting_is_busy"] = f14.voice.busy && f14.got.isEmpty
  var waited = 0
  while f14.voice.busy && waited < 500 { waited += 1; try? await Task.sleep(nanoseconds: 10_000_000) }
  checks["14_no_receipt_is_not_success"] = f14.got.isEmpty && !f14.voice.busy && !exists(dev14.takes[0].url) && f14.voice.note.contains("没有等到")
  dev14.takes[0].ended(true); await settle()
  checks["14_receipt_after_bound_ignored"] = f14.got.isEmpty && !f14.voice.busy
  f14.voice.toggle(); f14.voice.toggle()
  checks["14_records_again_after_bound"] = f14.got == [dev14.takes[1].url]
  checks["14_default_bound_is_short"] = VoiceCapture(device: dev14, folder: spool).grace == 5

  // 15 到上限的结束回执已排进主线程，家长随即放弃、表单已关（还没走到 onDisappear）：不交回已关的表单，删掉这一段临时文件，
  //    家长选的音频不动；随后新开的表单照常录、照常交回
  let dev15 = FakeVoice(), f15 = VoiceForm(dev15)
  dev15.status = .authorized; f15.voice.toggle()
  dev15.takes[0].ended(true)
  f15.open = false
  await settle()
  checks["15_end_after_close_not_handed_over"] = f15.got.isEmpty && !f15.voice.busy && !exists(dev15.takes[0].url) && exists(picked)
  f15.voice.discard()
  let f15b = VoiceForm(dev15)
  f15b.voice.toggle(); f15b.voice.toggle()
  checks["15_next_form_unaffected"] = f15b.got == [dev15.takes[1].url] && f15.got.isEmpty && exists(dev15.takes[1].url)

  // 16 停止后等回执时家长放弃、表单已关：迟到的“录成”不交回，删掉这一段；之后等待上限到了也不再动
  let dev16 = FakeVoice(), f16 = VoiceForm(dev16, grace: 0.05)
  dev16.status = .authorized; f16.voice.toggle(); dev16.takes[0].echo = nil; f16.voice.toggle()
  f16.open = false
  dev16.takes[0].ended(true); await settle()
  checks["16_ending_receipt_after_close_rejected"] = f16.got.isEmpty && !f16.voice.busy && !exists(dev16.takes[0].url)
  try? await Task.sleep(nanoseconds: 100_000_000); await settle()
  checks["16_bound_after_close_changes_nothing"] = f16.got.isEmpty && !f16.voice.busy
  f16.voice.discard()

  // 表单都离开：本表单录的临时文件全部删掉（检查程序随后核对目录）
  for f in [f0, f4, f5, f6, f9, f10, fb, f12, f13, f14, f15b] { f.close() }
  let data = try! JSONSerialization.data(withJSONObject: checks, options: [.sortedKeys])
  print(String(data: data, encoding: .utf8)!)
  exit(checks.values.allSatisfy { $0 } ? 0 : 1)
 }
}
'''


def sheet_source():
    text = (SOURCES / 'Workspace.swift').read_text()
    start = text.index('struct WrongAddSheet: View {')
    end = text.index('\nstruct ', start + 1)
    return text[start:end]


class NativeVoiceOwnerWiringTests(unittest.TestCase):
    """WrongAddSheet 的接线（源码结构核对，不代替可见界面验收）。"""

    def test_sheet_holds_save_and_close_while_voice_is_busy(self):
        sheet = sheet_source()
        self.assertIn('dirty: voice.busy ||', sheet, 'only a recording still counts as unsaved input')
        self.assertIn('canSave: !voice.busy &&', sheet, 'no save while permission is pending, recording or awaiting the end handover')
        submit = sheet[sheet.index('func submit() {'):]
        first = [line.strip() for line in submit.splitlines()[1:] if line.strip() and not line.strip().startswith('//')][0]
        self.assertEqual(first, 'guard !voice.busy else { return }', 'submit sends nothing while the voice is busy')
        self.assertIn('.onDisappear { voice.discard() }', sheet, 'leaving the form invalidates late receipts and removes its recordings')
        self.assertIn('voice.live = {', sheet)
        self.assertIn('opened != nil && owner?.sheet?.id == opened', sheet, 'live means the very sheet that opened is still shown')
        self.assertIn('Button(voice.busy ? "停止录音" : "录音")', sheet)
        record = next(l for l in sheet.splitlines() if '.probe("wrong-add-record")' in l)
        self.assertIn('.disabled(transcribing || voice.phase == .ending)', record, 'no second stop while waiting for the end receipt')
        for probe in ('wrong-add-audio', 'wrong-add-transcribe'):
            line = next(l for l in sheet.splitlines() if '.probe("%s")' % probe in l)
            self.assertIn('.disabled(transcribing || voice.busy)', line, probe)
        handover = re.search(r'voice\.finished = \{ url in ([^\n]*)\}', sheet)
        self.assertTrue(handover, 'the recording is handed back to this form only')
        self.assertNotIn('transcribe', handover.group(1), 'no automatic transcription after recording')
        self.assertNotIn('.recording', sheet)


@unittest.skipUnless(shutil.which('xcrun'), '需要 macOS 系统 swiftc')
class NativeVoiceOwnerTests(unittest.TestCase):
    def test_voice_belongs_to_the_form_that_recorded_it(self):
        arch = 'arm64' if platform.machine() == 'arm64' else 'x86_64'
        with tempfile.TemporaryDirectory(prefix='synthetic-native-voice-') as tmp:
            work, spool = Path(tmp) / 'build', Path(tmp) / 'tmp'
            work.mkdir()
            spool.mkdir()
            contract, binary = work / 'contract.swift', work / 'voice-owner'
            contract.write_text(CONTRACT)
            build = subprocess.run(
                ['xcrun', 'swiftc', '-swift-version', '5', '-parse-as-library', '-target', arch + '-apple-macos13.0',
                 *(str(SOURCES / name) for name in ('DesktopPolicy.swift', 'WorkspaceAPI.swift', 'Workspace.swift')),
                 str(contract), '-o', str(binary)],
                capture_output=True, text=True, timeout=600)
            self.assertEqual(build.returncode, 0, build.stderr[-4000:])
            env = {'PATH': '/usr/bin:/bin', 'HOME': tmp}
            run = subprocess.run([str(binary), str(spool)], capture_output=True, text=True, timeout=120, env=env)
            left = sorted(p.name for p in spool.iterdir())
        print(run.stdout)
        checks = json.loads(run.stdout) if run.stdout.strip().startswith('{') else {}
        self.assertTrue(checks and all(checks.values()), run.stdout[-4000:] + run.stderr[-2000:])
        self.assertEqual(run.returncode, 0)
        self.assertEqual(len(checks), 44, sorted(checks))
        # 每张表单离开后，本表单录的“口述-*.m4a”都已删掉；只剩检查程序自己放的“家长选的音频”。
        self.assertEqual(left, ['家长选的虚构音频.m4a'])


if __name__ == '__main__':
    unittest.main()
