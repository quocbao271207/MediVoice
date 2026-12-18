import AVFoundation

let SR = 16000

/// Audio session for a shared clinic screen: record and play, loudspeaker by default,
/// Bluetooth headsets allowed. Voice processing (echo cancellation) stays off here: the engine
/// is half-duplex and never listens while it speaks (same rule as the tablet).
enum AudioSession {
    static func configure() {
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetooth, .allowBluetoothA2DP])
        try? s.setPreferredSampleRate(48_000)
        try? s.setActive(true)
    }

    static func requestMic(_ done: @escaping (Bool) -> Void) {
        if #available(iOS 17.0, *) {
            AVAudioApplication.requestRecordPermission { done($0) }
        } else {
            AVAudioSession.sharedInstance().requestRecordPermission { done($0) }
        }
    }
}

/// Microphone at 16 kHz mono float. Chunks arrive on a serial queue, never on the audio thread.
final class Mic {
    private let engine = AVAudioEngine()
    private let target = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Double(SR), channels: 1, interleaved: false)!
    private let queue = DispatchQueue(label: "mv.mic")
    private(set) var running = false

    func start(_ onChunk: @escaping ([Float]) -> Void) throws {
        stop()
        let input = engine.inputNode
        let fmt = input.outputFormat(forBus: 0)
        guard let conv = AVAudioConverter(from: fmt, to: target) else { throw NSError(domain: "Mic", code: 1) }
        let ratio = Double(SR) / fmt.sampleRate
        input.installTap(onBus: 0, bufferSize: 4096, format: fmt) { [queue, target] buf, _ in
            let cap = AVAudioFrameCount(Double(buf.frameLength) * ratio + 64)
            guard let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: cap) else { return }
            var fed = false
            var err: NSError?
            conv.convert(to: out, error: &err) { _, status in
                if fed { status.pointee = .noDataNow; return nil }
                fed = true
                status.pointee = .haveData
                return buf
            }
            guard err == nil, let ch = out.floatChannelData, out.frameLength > 0 else { return }
            let chunk = Array(UnsafeBufferPointer(start: ch[0], count: Int(out.frameLength)))
            queue.async { onChunk(chunk) }
        }
        engine.prepare()
        do {
            try engine.start()
            running = true
        } catch {
            input.removeTap(onBus: 0)
            throw error
        }
    }

    func stop() {
        guard running else { return }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        running = false
    }

    static func rms(_ s: [Float]) -> Float {
        guard !s.isEmpty else { return 0 }
        var acc: Float = 0
        for v in s { acc += v * v }
        return (acc / Float(s.count)).squareRoot()
    }
}

/// Plays float PCM from a model voice; play() blocks until done, stop() interrupts.
final class Player {
    private let engine = AVAudioEngine()
    private let node = AVAudioPlayerNode()
    private let lock = NSLock()
    private var done: DispatchSemaphore?
    private(set) var playing = false

    init() { engine.attach(node) }

    func play(_ samples: [Float], rate: Int) {
        stop()
        guard !samples.isEmpty, let fmt = AVAudioFormat(standardFormatWithSampleRate: Double(rate), channels: 1),
              let buf = AVAudioPCMBuffer(pcmFormat: fmt, frameCapacity: AVAudioFrameCount(samples.count)) else { return }
        buf.frameLength = AVAudioFrameCount(samples.count)
        samples.withUnsafeBufferPointer { src in
            buf.floatChannelData![0].update(from: src.baseAddress!, count: samples.count)
        }
        engine.disconnectNodeOutput(node)
        engine.connect(node, to: engine.mainMixerNode, format: fmt)
        if !engine.isRunning { try? engine.start() }
        let sem = DispatchSemaphore(value: 0)
        lock.lock(); done = sem; playing = true; lock.unlock()
        node.scheduleBuffer(buf, at: nil, options: [], completionCallbackType: .dataPlayedBack) { _ in sem.signal() }
        node.play()
        sem.wait()
        lock.lock(); if done === sem { done = nil; playing = false }; lock.unlock()
    }

    func stop() {
        lock.lock()
        let sem = done
        done = nil
        playing = false
        lock.unlock()
        if sem != nil {
            node.stop()
            sem?.signal()
        }
    }
}

/// Apple's on-device voices (AVSpeechSynthesizer): the fastest path to first audio on iPhone and
/// the fallback when the model voices are not copied. speak() blocks until done or stopped.
final class SystemVoice: NSObject, AVSpeechSynthesizerDelegate {
    static let locales = ["vi": "vi-VN", "en": "en-US", "zh": "zh-CN", "ko": "ko-KR"]
    private let synth = AVSpeechSynthesizer()
    private var done: DispatchSemaphore?
    private var onStart: (() -> Void)?
    private(set) var speaking = false

    override init() {
        super.init()
        synth.delegate = self
        synth.usesApplicationAudioSession = true
    }

    func voice(_ lang: String) -> AVSpeechSynthesisVoice? {
        AVSpeechSynthesisVoice(language: Self.locales[lang] ?? lang)
    }

    /// False when no voice for this language is installed on the device (Settings › Accessibility › Spoken Content › Voices).
    @discardableResult
    func speak(_ text: String, lang: String, onStart: @escaping () -> Void) -> Bool {
        guard let v = voice(lang) else { return false }
        let u = AVSpeechUtterance(string: text)
        u.voice = v
        u.rate = AVSpeechUtteranceDefaultSpeechRate
        let sem = DispatchSemaphore(value: 0)
        done = sem
        self.onStart = onStart
        speaking = true
        DispatchQueue.main.async { self.synth.speak(u) }
        _ = sem.wait(timeout: .now() + 120)
        speaking = false
        return true
    }

    func stop() {
        DispatchQueue.main.async { self.synth.stopSpeaking(at: .immediate) }
    }

    func speechSynthesizer(_ s: AVSpeechSynthesizer, didStart u: AVSpeechUtterance) {
        onStart?(); onStart = nil
    }

    func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish u: AVSpeechUtterance) { done?.signal(); done = nil }
    func speechSynthesizer(_ s: AVSpeechSynthesizer, didCancel u: AVSpeechUtterance) { done?.signal(); done = nil }
}
