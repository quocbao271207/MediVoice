import Foundation
import UIKit

/// One translated turn, in the shape the web UI reads (web/src/api.ts: Turn / Outcome).
final class Turn {
    let id: Int
    let time: String
    let src: String
    let tgt: String
    let source: String
    let translated: String
    let kind: String
    let error: String
    let asrMs: Int64?
    let mtMs: Int64?
    var ttsFirstMs: Int64?
    var totalMs: Int64?

    init(id: Int, src: String, tgt: String, source: String, translated: String?, asrMs: Int64?, mtMs: Int64?) {
        // translated == nil means the model refused or failed: the turn is kept as an error.
        self.id = id
        time = clock()
        self.src = src
        self.tgt = tgt
        self.source = source
        self.translated = translated ?? ""
        kind = translated == nil ? "error" : "ok"
        error = translated == nil ? "Không dịch được câu này" : ""
        self.asrMs = asrMs
        self.mtMs = mtMs
    }

    func json() -> JSON {
        var j: JSON = ["request_id": id, "time": time, "source_lang": src, "target_lang": tgt]
        j["source_text"] = source
        j["translated_text"] = translated
        j["kind"] = kind
        j["codes"] = [Any]()
        j["reasons"] = [Any]()
        j["origin"] = kind == "error" ? "ERROR" : "MT"
        j["engine"] = "hy_mt"
        j["asr_confidence"] = null
        j["asr_ms"] = orNull(asrMs)
        j["mt_ms"] = orNull(mtMs)
        j["tts_first_ms"] = orNull(ttsFirstMs)
        j["total_ms"] = orNull(totalMs)
        j["emergency"] = null
        return j
    }
}

/// The phone's whole back end: state, the pipeline (ASR -> MT -> TTS) and the state stream.
/// A port of android/.../Engine.kt, which mirrors src/web/backend.py snapshot() for the
/// Phiên dịch screen: Từng câu (record / type), Hội thoại (continuous listening), full-screen
/// subtitles and Vivi. Health, Learn, long passages and the safety gate stay on the laptop.
final class Engine {
    let models: Models
    let asr: Asr
    let modelTts: ModelTts
    let mt: Mt
    private let systemVoice = SystemVoice()
    private let player = Player()
    private let mic = Mic()

    private let work = DispatchQueue(label: "mv.work")        // one pipeline at a time
    private let lock = NSLock()
    private var nextId = 0
    private var history: [Turn] = []
    private let startedAt = Date()

    // --- state (read under lock by snapshot()) --------------------------------------------
    private var stage = "IDLE"
    private var banner = "Đang nạp model…"
    private var pair = "vi-en"
    private var direction = "vi_to_en"
    private var autoPlay = true
    private var voice = "female"
    /// "system" (Apple voices, fastest first audio) or "model" (Supertonic / Melo when copied).
    private var ttsEngine = UserDefaults.standard.string(forKey: "tts_engine") ?? "system"
    /// Emergency alert sound (Cài đặt › Đọc bản dịch). The web UI plays the beeps itself; the
    /// server only has to remember the choice, or the switch flips back off.
    private var alertSound = UserDefaults.standard.bool(forKey: "alert_sound")
    private var transcript = ""
    private var outcome: Turn?
    private var speaking = false
    private var recActive = false
    private var signActive = false
    private var recStart: Int64 = 0
    private var level: Float = 0
    private var contActive = false
    private var contStarted: Double?
    private var convRun: JSON?
    private var segments: [(String, String)] = []           // phase, source text
    private var modelState = ["hy_mt": "LOADING", "asr": "LOADING", "tts": "LOADING"]
    private var version = 0
    private var replayAudio: (turnId: Int, clip: ([Float], Int))?
    private var replayGeneration = 0
    private var turnGeneration = 0

    var onChange: (() -> Void)?
    var onMeter: ((JSON) -> Void)?

    init(models: Models) {
        self.models = models
        let cores = ProcessInfo.processInfo.activeProcessorCount
        asr = Asr(models, threads: min(4, cores))
        modelTts = ModelTts(models, threads: min(4, cores))
        mt = Mt(model: models.mt, threads: min(4, cores))
    }

    private func mutate(_ f: () -> Void) {
        lock.lock(); f(); version += 1; lock.unlock()
        onChange?()
    }

    private func read<T>(_ f: () -> T) -> T { lock.lock(); defer { lock.unlock() }; return f() }

    private var src: String { read { String(direction.components(separatedBy: "_to_")[0]) } }
    private var tgt: String { read { String(direction.components(separatedBy: "_to_")[1]) } }
    private var other: String { read { String(pair.split(separator: "-")[1]) } }

    // --- start-up --------------------------------------------------------------------------
    func warmUp() {
        work.async { [self] in
            let missing = models.missing()
            if models.hasAsr {
                mutate { modelState["asr"] = "LOADING" }
                asr.warm("vi"); asr.warm(other)
                mutate { modelState["asr"] = "READY" }
            } else {
                mutate { modelState["asr"] = "ERROR" }
            }
            if ttsEngine == "model" && modelTts.available("vi") { modelTts.warm("vi") }
            mutate { modelState["tts"] = "READY" }
            if models.hasMt {
                let ok = mt.load()
                mutate { modelState["hy_mt"] = ok ? "READY" : "ERROR" }
            } else {
                mutate { modelState["hy_mt"] = "ERROR" }
            }
            mutate {
                if missing.isEmpty {
                    banner = modelState["hy_mt"] == "READY"
                        ? "Sẵn sàng. Bấm micro rồi nói, hoặc gõ câu cần dịch."
                        : "Không nạp được model dịch."
                } else {
                    banner = "Thiếu \(missing.count) tệp model trong Tệp › MediVoice › models (vd. \(missing[0])). Màn hình ký hiệu vẫn dùng được."
                }
            }
        }
    }

    // --- snapshot (api.ts Snapshot) ---------------------------------------------------------
    func snapshot() -> JSON {
        lock.lock(); defer { lock.unlock() }
        let tail = history.suffix(20).map { $0.json() }
        let pairs: [JSON] = [("vi-en", "Việt ⇄ Anh"), ("vi-zh", "Việt ⇄ Trung"), ("vi-ko", "Việt ⇄ Hàn")].map {
            ["id": $0.0, "label": $0.1, "status": "ready", "active": $0.0 == pair, "note": ""]
        }
        let segs: [JSON] = segments.map { ["phase": $0.0, "source_text": $0.1] }
        let parts = direction.components(separatedBy: "_to_")
        let voices = ttsEngine == "model" ? "Supertonic / Melo" : "hệ thống iOS"
        var out: JSON = ["version": version, "fake": false, "mic_replay": null]
        // The web UI's "android" flag means: phone/tablet build, no safety gate yet, hide the
        // laptop-only screens (web/src/ui.tsx useNoSafetyGate, styles/base.css). The real OS is
        // reported in /api/system host.platform.
        out["platform"] = "android"
        out["stage"] = stage
        out["banner"] = banner
        out["worker_status"] = "iPhone/iPad · ASR sherpa-onnx · dịch HY-MT1.5 1.8B (Metal) · giọng \(voices)"
        out["direction"] = direction
        out["pair"] = pair
        out["source_lang"] = parts[0]
        out["target_lang"] = parts[1]
        out["model_tier"] = "hy_mt"
        out["effective_tier"] = "hy_mt"
        out["voice"] = voice
        out["auto_play"] = autoPlay
        out["alert_sound"] = alertSound
        out["models"] = modelState
        out["tts_note"] = ""
        out["transcript"] = transcript
        out["asr_confidence"] = null
        out["mismatch_warning"] = null
        let elapsed = recActive ? Double(nowMs() - recStart) / 1000 : 0.0
        out["recording"] = ["active": recActive, "elapsed_s": elapsed, "level": Double(level), "max_s": 15.0] as JSON
        out["speaking"] = speaking
        out["busy"] = stage != "IDLE"
        out["continuous"] = ["active": contActive, "started_at": orNull(contStarted), "segments": segs] as JSON
        out["conv_run"] = orNull(convRun)
        out["history_count"] = history.count
        out["history_tail"] = tail
        out["pairs"] = pairs
        out["translation_modes"] = JSON()
        out["batch"] = null
        out["guard"] = null
        out["practice"] = ["active": false, "level": 0.0] as JSON
        if let o = outcome {
            var j = o.json()
            j["is_current"] = true; j["confirmed"] = true; j["needs_confirm"] = false; j["error"] = o.error
            out["outcome"] = j
        } else {
            out["outcome"] = null
        }
        return out
    }

    func historyJson(after: Int) -> JSON {
        read { ["items": history.filter { $0.id > after }.map { $0.json() }] }
    }

    // --- actions ---------------------------------------------------------------------------
    func choosePair(_ p: String) {
        guard ["vi-en", "vi-zh", "vi-ko"].contains(p), !read({ recActive || contActive }) else { return }
        let o = String(p.split(separator: "-")[1])
        if read({ pair != p || direction != "vi_to_\(o)" }) { clearOutcome() }
        mutate { pair = p; direction = "vi_to_\(o)"; banner = "Đã chọn cặp \(p.uppercased())." }
        if models.hasAsr { work.async { self.asr.warm(o) } }
    }

    func chooseDirection(_ d: String?) {
        guard !read({ recActive || contActive }) else { return }
        let o = other
        if read({ d != direction }) { clearOutcome() }
        mutate {
            let parts = direction.components(separatedBy: "_to_")
            if let d, d == "vi_to_\(o)" || d == "\(o)_to_vi" { direction = d } else { direction = "\(parts[1])_to_\(parts[0])" }
            let now = direction.components(separatedBy: "_to_")
            banner = "Đã đổi chiều dịch: \(Engine.name(now[0])) → \(Engine.name(now[1]))."
        }
    }

    func reset() {
        stopSignListen()
        stopConversation()
        clearOutcome()
        mutate {
            recActive = false; history.removeAll(); transcript = ""; banner = "Phiên mới."
            segments.removeAll(); convRun = nil; contStarted = nil
        }
    }

    private func clearOutcome() {
        mutate { turnGeneration += 1; outcome = nil; replayAudio = nil }
        stopAudio()
    }

    func stopAudio() {
        lock.lock(); replayGeneration += 1; lock.unlock()
        player.stop()
        systemVoice.stop()
    }

    func replay() {
        lock.lock()
        replayGeneration += 1
        let (result, generation) = (outcome, replayGeneration)
        lock.unlock()
        guard let turn = result, turn.kind == "ok",
              !turn.translated.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        func current() -> Bool {
            read {
                replayGeneration == generation && outcome === turn && direction == "\(turn.src)_to_\(turn.tgt)"
                    && stage == "IDLE" && !recActive && !contActive && !signActive && !speaking
            }
        }
        guard current() else { return }
        work.async { [self] in
            guard current() else { return }
            if read({ ttsEngine }) == "model" && modelTts.available(turn.tgt) {
                // Auto-play may be off. Only the current translation can supply replay audio.
                let cached = read { replayAudio?.turnId == turn.id ? replayAudio?.clip : nil }
                let clip = cached ?? modelTts.synth(turn.translated, lang: turn.tgt)
                guard current() else { return }
                mutate { replayAudio = (turn.id, clip) }
                play(clip)
            } else if !speakSystem(turn.translated, lang: turn.tgt, onStart: {}) {
                mutate { banner = "Máy chưa có giọng đọc \(Engine.name(turn.tgt))." }
            }
        }
    }

    /// Reads a sentence aloud as it is, with no translation: the sign screen uses it for the
    /// patient's confirmed signed sentence or a curated phrase (laptop: /api/learn/speak).
    func speakText(_ text: String, lang: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, Engine.names[lang] != nil, !read({ signActive }) else { return }
        stopAudio()
        let generation = read { replayGeneration }
        work.async { [self] in
            guard read({ replayGeneration == generation }) else { return }
            if read({ ttsEngine }) == "model" && modelTts.available(lang) {
                let clip = modelTts.synth(t, lang: lang)
                guard read({ replayGeneration == generation }) else { return }
                play(clip)
            } else {
                if !speakSystem(t, lang: lang, onStart: {}) {
                    mutate { banner = "Máy chưa có giọng đọc \(Engine.name(lang)). Cài trong Cài đặt › Trợ năng › Nội dung được đọc › Giọng nói." }
                }
            }
        }
    }

    func translateText(_ text: String, allowAutoPlay: Bool = true) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, !read({ contActive || signActive }) else { return }
        clearOutcome()
        let (s, g, generation) = (src, tgt, read { turnGeneration })
        work.async { self.pipeline(nil, typed: t, s, g, generation, allowAutoPlay: allowAutoPlay) }
    }

    // Nói → Kí uses the local Vietnamese recognizer only. It must never create a
    // translation, add a turn to history, or play audio. All clip state is owned
    // by signQueue so a delayed VAD callback cannot finish the next recording.
    private final class SignClip {
        var samples: [Float] = []
        var heard = false
        let reply: (JSON) -> Void
        init(_ reply: @escaping (JSON) -> Void) { self.reply = reply }
    }
    private let signQueue = DispatchQueue(label: "mv.sign.mic")
    private var signClip: SignClip?

    func signListen(_ reply: @escaping (JSON) -> Void) {
        signQueue.async { [self] in
            guard models.exists(models.vad), models.hasAsr else {
                reply(["ok": false, "reason": "no_model", "message": "Thiếu mô hình tiếng Việt. Bạn có thể nhập chữ."])
                return
            }
            lock.lock()
            guard !recActive && !contActive && !signActive && !speaking && stage == "IDLE" else {
                lock.unlock()
                reply(["ok": false, "reason": "busy", "message": "Micro đang bận."])
                return
            }
            signActive = true
            lock.unlock()
            stopAudio()
            let clip = SignClip(reply)
            signClip = clip
            let vad = makeVad(models.vad, minSilence: 0.8, maxSpeech: 10)
            do {
                try mic.start { [weak self, weak clip] chunk in
                    guard let self, let clip else { return }
                    self.signQueue.async { [self] in
                        guard self.signClip === clip else { return }
                        clip.samples.append(contentsOf: chunk)
                        vad.acceptWaveform(samples: chunk)
                        if vad.isSpeechDetected() { clip.heard = true }
                        if (clip.heard && !vad.isSpeechDetected() && !vad.isEmpty()) || clip.samples.count >= 10 * SR {
                            self.finishSignListen(clip)
                        }
                    }
                }
            } catch {
                signClip = nil
                mutate { signActive = false }
                reply(["ok": false, "reason": "mic", "message": "Không mở được micro. Bạn có thể nhập chữ."])
                return
            }
            signQueue.asyncAfter(deadline: .now() + 10) { [weak self, weak clip] in
                if let clip { self?.finishSignListen(clip) }
            }
        }
    }

    func stopSignListen() {
        signQueue.async { [self] in
            if let clip = signClip { finishSignListen(clip) }
        }
    }

    private func finishSignListen(_ clip: SignClip) {
        guard signClip === clip else { return }
        signClip = nil
        mic.stop()
        guard clip.samples.count >= SR / 4 else {
            mutate { signActive = false }
            clip.reply(["ok": false, "reason": "no_speech", "message": "Chưa nghe thấy lời nói."])
            return
        }
        work.async { [self] in
            let t0 = nowMs()
            let text = asr.transcribe("vi", clip.samples).trimmingCharacters(in: .whitespacesAndNewlines)
            mutate { signActive = false }
            if text.isEmpty {
                clip.reply(["ok": false, "reason": "no_speech", "message": "Chưa nghe thấy lời nói."])
            } else {
                clip.reply(["ok": true, "text": text, "asr_ms": nowMs() - t0])
            }
        }
    }

    /// Từng câu: start / stop / toggle the microphone; ends by itself after a pause or 15 s.
    func record(_ action: String) {
        let (active, cont, st) = read { (recActive, contActive || signActive, stage) }
        if action == "stop" || (action == "toggle" && active) {
            mutate { recActive = false }
        } else if !active && !cont && st == "IDLE" {
            startRecording()
        }
    }

    private func startRecording() {
        guard models.exists(models.vad), models.hasAsr else {
            mutate { banner = "Chưa có model nhận giọng. Gõ câu cần dịch, hoặc chép model vào Tệp › MediVoice." }
            return
        }
        clearOutcome()
        mutate { recActive = true; recStart = nowMs(); stage = "RECORDING_MIC"; banner = "Đang nghe… nói hết câu rồi dừng." }
        let vad = makeVad(models.vad, minSilence: 0.8, maxSpeech: 15)
        var samples: [Float] = []
        var heard = false
        var lastMeter: Int64 = 0
        let (s, g, generation) = (src, tgt, read { turnGeneration })
        do {
            try mic.start { [self] chunk in
                guard read({ recActive }) else { return }
                samples.append(contentsOf: chunk)
                let lv = Mic.rms(chunk)
                vad.acceptWaveform(samples: chunk)
                if vad.isSpeechDetected() { heard = true }
                let now = nowMs()
                var end = heard && !vad.isSpeechDetected() && !vad.isEmpty()   // end of sentence
                if now - read({ recStart }) > 15_000 { end = true }
                lock.lock(); level = lv; if end { recActive = false }; lock.unlock()
                if now - lastMeter > 80 {
                    lastMeter = now
                    onMeter?(["active": true, "elapsed_s": Double(now - read({ recStart })) / 1000, "level": Double(lv)])
                }
                if end { finishRecording(samples, s, g, generation) }
            }
        } catch {
            mutate { recActive = false; stage = "IDLE"; banner = "Không mở được micro." }
        }
        // A stop pressed in the UI flips recActive; the watcher below closes the mic then.
        DispatchQueue.global().async { [self] in
            while read({ recActive }) { usleep(50_000) }
            if mic.running { finishRecording(samples, s, g, generation) }
        }
    }

    private let finishLock = NSLock()
    private func finishRecording(_ samples: [Float], _ s: String, _ g: String, _ generation: Int) {
        finishLock.lock(); defer { finishLock.unlock() }
        guard mic.running else { return }
        mic.stop()
        mutate { level = 0; recActive = false }
        guard read({ turnGeneration == generation }) else { mutate { stage = "IDLE" }; return }
        if samples.count < SR / 3 {
            mutate { stage = "IDLE"; banner = "Chưa nghe thấy lời nói." }
            return
        }
        work.async { self.pipeline(samples, typed: nil, s, g, generation) }
    }

    /// ASR (when audio) -> MT -> TTS; records the turn; plays it when auto-play is on.
    private func pipeline(_ audio: [Float]?, typed: String?, _ s: String, _ t: String, _ generation: Int,
                          allowAutoPlay: Bool = true) {
        guard read({ turnGeneration == generation }) else { mutate { stage = "IDLE" }; return }
        var asrMs: Int64?
        let text: String
        if let audio {
            mutate { stage = "TRANSCRIBING_ASR"; banner = "Đang nhận dạng giọng nói…" }
            let a0 = nowMs()
            text = asr.transcribe(s, audio)
            asrMs = nowMs() - a0
            guard read({ turnGeneration == generation }) else { mutate { stage = "IDLE" }; return }
            mutate { transcript = text }
            if text.isEmpty {
                mutate { stage = "IDLE"; banner = "Chưa nhận được lời nói, mời nói lại." }
                return
            }
        } else {
            text = typed ?? ""
            mutate { transcript = text }
        }
        guard models.hasMt else {
            mutate { stage = "IDLE"; banner = "Chưa có model dịch (mt/HY-MT1.5-1.8B-Q4_K_M.gguf)." }
            return
        }
        mutate { stage = "TRANSLATING_MT"; banner = "Đang dịch…" }
        let m0 = nowMs()
        let out = mt.translate(text, src: s, tgt: t)
        let mtMs = nowMs() - m0
        guard let turn = addTurn(src: s, tgt: t, source: text, translated: out, asrMs: asrMs, mtMs: mtMs, generation: generation) else {
            mutate { stage = "IDLE" }
            return
        }
        guard let out else {
            mutate { stage = "IDLE"; banner = "Không dịch được câu này, mời nói lại." }
            return
        }
        // A signed sentence must be confirmed before speech. The request can
        // suppress automatic audio, but cannot enable it over the user's setting.
        if allowAutoPlay && read({ autoPlay }) {
            mutate { stage = "SYNTHESIZING_TTS" }
            speak(out, lang: t, turn: turn, asrMs: asrMs ?? 0, mtMs: mtMs, generation: generation)
        } else {
            turn.totalMs = (asrMs ?? 0) + mtMs
        }
        mutate {
            stage = "IDLE"
            guard generation == turnGeneration else { return }
            banner = contActive ? "Đang nghe liên tục…" : "Xong. Bấm micro để nói câu tiếp."
        }
    }

    private func addTurn(src s: String, tgt t: String, source: String, translated: String?, asrMs: Int64?, mtMs: Int64?, generation: Int) -> Turn? {
        var result: Turn?
        mutate {
            // Ignore a late result if the turn was superseded or the user reset the session.
            guard generation == turnGeneration else { return }
            nextId += 1
            let turn = Turn(id: nextId, src: s, tgt: t, source: source, translated: translated, asrMs: asrMs, mtMs: mtMs)
            history.append(turn)
            if history.count > 600 { history.removeFirst() }
            outcome = turn
            result = turn
        }
        return result
    }

    /// Speaks with the chosen voice engine and fills tts_first_ms / total_ms.
    private func speak(_ text: String, lang: String, turn: Turn, asrMs: Int64, mtMs: Int64, generation: Int) {
        guard read({ generation == turnGeneration && outcome === turn }) else { return }
        let s0 = nowMs()
        if read({ ttsEngine }) == "model" && modelTts.available(lang) {
            let clip = modelTts.synth(text, lang: lang)
            turn.ttsFirstMs = nowMs() - s0
            turn.totalMs = asrMs + mtMs + turn.ttsFirstMs!
            guard read({ generation == turnGeneration && outcome === turn }) else { return }
            mutate { replayAudio = (turn.id, clip); banner = "Đang đọc bản dịch." }
            play(clip)
        } else {
            guard read({ generation == turnGeneration && outcome === turn }) else { return }
            mutate { banner = "Đang đọc bản dịch." }
            let ok = speakSystem(text, lang: lang) { [self] in
                turn.ttsFirstMs = nowMs() - s0
                turn.totalMs = asrMs + mtMs + turn.ttsFirstMs!
                mutate {}
            }
            if !ok { mutate { banner = "Máy chưa có giọng đọc \(Engine.name(lang)). Cài trong Cài đặt › Trợ năng › Nội dung được đọc › Giọng nói." } }
        }
    }

    @discardableResult
    private func speakSystem(_ text: String, lang: String, onStart: @escaping () -> Void) -> Bool {
        mutate { speaking = true }
        defer { mutate { speaking = false } }
        return systemVoice.speak(text, lang: lang, onStart: onStart)
    }

    private func play(_ clip: ([Float], Int)) {
        mutate { speaking = true }
        player.play(clip.0, rate: clip.1)
        mutate { speaking = false }
    }

    // --- Hội thoại: continuous listening ------------------------------------------------------
    private let segQueue = DispatchQueue(label: "mv.segments")
    private var listenVad: SherpaOnnxVoiceActivityDetectorWrapper?

    func startConversation() {
        guard !read({ contActive || recActive || signActive || stage != "IDLE" }), models.exists(models.vad), models.hasAsr else { return }
        clearOutcome()
        // Bind the microphone and queued work to this run, even if a new run starts immediately.
        let generation = read { turnGeneration }
        let started = Date().timeIntervalSince1970
        mutate {
            recActive = false; contActive = true; contStarted = started
            convRun = ["after": nextId, "started": started, "stopped": null]
            banner = "Đang nghe liên tục: cứ nói tự nhiên, từng câu sẽ được dịch và đọc."
        }
        let vad = makeVad(models.vad, minSilence: 0.6, maxSpeech: 15)
        listenVad = vad
        var wasSpeech = false
        var lastMeter: Int64 = 0
        do {
            try mic.start { [self] chunk in
                guard read({ contActive && generation == turnGeneration }) else { return }
                // half-duplex: never listen to our own loudspeaker
                if read({ speaking }) || player.playing || systemVoice.speaking { vad.reset(); return }
                let lv = Mic.rms(chunk)
                vad.acceptWaveform(samples: chunk)
                let speech = vad.isSpeechDetected()
                if speech != wasSpeech {
                    wasSpeech = speech
                    mutate {
                        guard contActive && generation == turnGeneration else { return }
                        segments.removeAll { $0.0 == "speaking" }
                        if speech { segments.append(("speaking", "")) }
                    }
                }
                while !vad.isEmpty() {
                    let seg = vad.front().samples
                    vad.pop()
                    if seg.count >= SR / 3 {
                        mutate {
                            guard contActive && generation == turnGeneration else { return }
                            segments.append(("queued", ""))
                        }
                        segQueue.async { self.handleSegment(seg, generation: generation) }
                    }
                }
                lock.lock()
                guard contActive && generation == turnGeneration else { lock.unlock(); return }
                level = lv
                lock.unlock()
                let now = nowMs()
                if now - lastMeter > 120 {
                    lastMeter = now
                    onMeter?(["active": false, "elapsed_s": 0, "level": Double(lv)])
                }
            }
        } catch {
            mutate {
                guard generation == turnGeneration else { return }
                contActive = false; banner = "Không mở được micro."
            }
        }
    }

    func stopConversation() {
        guard read({ contActive }) else { return }
        mutate {
            contActive = false
            turnGeneration += 1
            convRun?["stopped"] = Date().timeIntervalSince1970
            segments.removeAll()
            level = 0
            banner = "Đã dừng nghe."
        }
        mic.stop()
    }

    private func handleSegment(_ seg: [Float], generation: Int) {
        guard read({ contActive && generation == turnGeneration }) else { return }
        let o = other
        setFirstQueued("transcribing", "", generation: generation)
        let lang = models.exists(models.lid.appendingPathComponent("tiny-encoder.int8.onnx")) ? asr.detect(seg) : "vi"
        let s = lang == o ? o : "vi"
        let t = s == "vi" ? o : "vi"
        let a0 = nowMs()
        let text = asr.transcribe(s, seg)
        let asrMs = nowMs() - a0
        guard read({ contActive && generation == turnGeneration }) else { return }
        if text.isEmpty { dropFirst(generation); return }
        setFirstQueued("translating", text, generation: generation)
        mutate {
            guard contActive && generation == turnGeneration else { return }
            direction = "\(s)_to_\(t)"
        }
        let m0 = nowMs()
        let out = mt.translate(text, src: s, tgt: t)
        let mtMs = nowMs() - m0
        dropFirst(generation)
        guard let turn = addTurn(src: s, tgt: t, source: text, translated: out, asrMs: asrMs, mtMs: mtMs, generation: generation) else { return }
        if let out, read({ autoPlay }) {
            work.sync { speak(out, lang: t, turn: turn, asrMs: asrMs, mtMs: mtMs, generation: generation) }
        } else {
            turn.totalMs = asrMs + mtMs
            mutate {}
        }
    }

    private func setFirstQueued(_ phase: String, _ text: String, generation: Int) {
        mutate {
            guard contActive && generation == turnGeneration else { return }
            if let i = segments.firstIndex(where: { $0.0 != "speaking" }) { segments[i] = (phase, text) }
        }
    }

    private func dropFirst(_ generation: Int) {
        mutate {
            guard contActive && generation == turnGeneration else { return }
            if let i = segments.firstIndex(where: { $0.0 != "speaking" }) { segments.remove(at: i) }
        }
    }

    // --- system page (Settings › Hệ thống) ----------------------------------------------------
    func system() -> JSON {
        let totals = read { history.compactMap { $0.totalMs } }.sorted()
        func stat(_ v: [Int64]) -> Any {
            if v.isEmpty { return null }
            let s: JSON = ["p50": v[v.count / 2], "p95": v[min(v.count - 1, v.count * 95 / 100)], "max": v.last!, "n": v.count]
            return s
        }
        let states = read { modelState }
        let voices = read { ttsEngine }
        let rows: [(String, String, URL, String)] = [
            ("asr", "ASR (gipformer, Parakeet, SenseVoice)", models.asrEn, "CPU"),
            ("hy_mt", "HY-MT1.5 1.8B Q4_K_M", models.mt, mt.gpuLayers > 0 ? "GPU (Metal)" : "CPU"),
            ("tts", voices == "model" ? "Supertonic 3 / MeloTTS" : "Giọng hệ thống iOS", models.ttsSupertonic, "CPU"),
        ]
        var list: [JSON] = []
        for (id, name, url, device) in rows {
            var row: JSON = ["id": id, "name": name, "short": name, "state": states[id] ?? "NOT_LOADED"]
            row["exists"] = models.exists(url) || id == "tts"
            row["size_mb"] = models.sizeMB(url)
            row["dtype"] = "int8 / q4"
            row["device"] = device
            row["sha"] = ""
            row["verified"] = false
            list.append(row)
        }
        var info = utsname()
        uname(&info)
        let machine = withUnsafePointer(to: &info.machine) { $0.withMemoryRebound(to: CChar.self, capacity: 1) { String(cString: $0) } }
        let (auto, voiceName) = read { (autoPlay, voice) }
        var out: JSON = ["fake": false, "app_version": "iOS " + (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "2.1.3")]
        out["release_banner"] = "Bản thử nghiệm trên iPhone/iPad. Không thay thế phiên dịch viên hay đánh giá lâm sàng."
        out["hardware"] = "\(UIDevice.current.model) · \(machine)"
        out["manifest_verifying"] = false
        out["models"] = list
        out["model_states"] = states
        out["tiers"] = [["id": "hy_mt", "label": "HY-MT1.5 1.8B (iOS)"] as JSON]
        var settings: JSON = ["auto_play": auto, "voice": voiceName, "model_tier": "hy_mt"]
        settings["safety_gate"] = "advisory"
        settings["numbers_as_words"] = false
        settings["tts_engine"] = voices
        out["settings"] = settings
        out["offline"] = ["bind": "127.0.0.1:8765", "hf_hub_offline": true, "transformers_offline": true, "external_assets": false] as JSON
        var latency: JSON = ["total": stat(totals), "tts_first": null, "asr": null, "mt": null]
        latency["under_2s"] = totals.filter { $0 < 2000 }.count
        latency["simulated"] = false
        out["latency"] = latency
        var host: JSON = ["platform": "\(UIDevice.current.systemName) \(UIDevice.current.systemVersion)"]
        host["cpu_count"] = ProcessInfo.processInfo.activeProcessorCount
        host["processor"] = machine
        host["server_rss_mb"] = Engine.residentMB()
        out["host"] = host
        out["worker_log_tail"] = [Any]()
        out["audit"] = [Any]()
        out["uptime_s"] = Int(Date().timeIntervalSince(startedAt))
        out["turn_log_dir"] = "(không ghi)"
        return out
    }

    func settings(_ body: JSON) {
        mutate {
            if let v = body["auto_play"] as? Bool { autoPlay = v }
            if let v = body["voice"] as? String { voice = v }
            if let v = body["alert_sound"] as? Bool {
                alertSound = v
                UserDefaults.standard.set(v, forKey: "alert_sound")
            }
            if let v = body["tts_engine"] as? String, ["system", "model"].contains(v) {
                ttsEngine = v
                UserDefaults.standard.set(v, forKey: "tts_engine")
            }
        }
        if let p = body["pair"] as? String { choosePair(p) }
    }

    static func residentMB() -> Int {
        var info = mach_task_basic_info()
        var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size) / 4
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), $0, &count) }
        }
        return kr == KERN_SUCCESS ? Int(info.resident_size / (1024 * 1024)) : 0
    }

    static let names = ["vi": "Việt", "en": "Anh", "zh": "Trung", "ko": "Hàn"]
    static func name(_ c: String) -> String { names[c] ?? c }
}
