import Foundation

// sherpa-onnx v2.0.1 through its Swift wrapper (App/Vendor/SherpaOnnx.swift, copied by
// setup_mac.sh from swift-api-examples/ at the same tag). Signatures checked against that file.
// Same models and settings as the Android tablet (android/.../Speech.kt, Audio.kt).

/// Speech recognition: one recogniser per language, built on first use.
final class Asr {
    private let m: Models
    private let threads: Int
    /// "cpu" or "coreml". CoreML is worth an A/B on the encoders (Neural Engine); keep "cpu" until measured.
    var provider = "cpu"
    private var recognizers: [String: SherpaOnnxOfflineRecognizer] = [:]
    private var slid: SherpaOnnxSpokenLanguageIdentificationWrapper?
    private let lock = NSLock()

    init(_ m: Models, threads: Int) {
        self.m = m
        self.threads = threads
    }

    private func path(_ dir: URL, _ name: String) -> String { dir.appendingPathComponent(name).path }

    private func recognizer(_ lang: String) -> SherpaOnnxOfflineRecognizer {
        lock.lock(); defer { lock.unlock() }
        if let r = recognizers[lang] { return r }
        let model: SherpaOnnxOfflineModelConfig
        switch lang {
        case "vi":
            model = sherpaOnnxOfflineModelConfig(
                tokens: path(m.asrVi, "tokens.txt"),
                transducer: sherpaOnnxOfflineTransducerModelConfig(
                    encoder: path(m.asrVi, "encoder.int8.onnx"),
                    decoder: path(m.asrVi, "decoder.onnx"),
                    joiner: path(m.asrVi, "joiner.int8.onnx")),
                numThreads: threads, provider: provider, modelType: "transducer")
        case "en":
            model = sherpaOnnxOfflineModelConfig(
                tokens: path(m.asrEn, "tokens.txt"),
                transducer: sherpaOnnxOfflineTransducerModelConfig(
                    encoder: path(m.asrEn, "encoder.int8.onnx"),
                    decoder: path(m.asrEn, "decoder.int8.onnx"),
                    joiner: path(m.asrEn, "joiner.int8.onnx")),
                numThreads: threads, provider: provider, modelType: "nemo_transducer")
        default:
            model = sherpaOnnxOfflineModelConfig(
                tokens: path(m.asrSense, "tokens.txt"),
                numThreads: threads, provider: provider,
                senseVoice: sherpaOnnxOfflineSenseVoiceModelConfig(
                    model: path(m.asrSense, "model.int8.onnx"), language: lang, useInverseTextNormalization: true))
        }
        var config = sherpaOnnxOfflineRecognizerConfig(
            featConfig: sherpaOnnxFeatureConfig(sampleRate: SR, featureDim: 80), modelConfig: model)
        let r = SherpaOnnxOfflineRecognizer(config: &config)
        recognizers[lang] = r
        return r
    }

    func warm(_ lang: String) { _ = recognizer(lang) }

    func transcribe(_ lang: String, _ samples: [Float]) -> String {
        Asr.finish(recognizer(lang).decode(samples: samples, sampleRate: SR).text, lang: lang)
    }

    /// Spoken language of a segment (Whisper tiny), as "vi", "en", "zh", "ko"...
    func detect(_ samples: [Float]) -> String {
        lock.lock(); defer { lock.unlock() }
        if slid == nil {
            var cfg = sherpaOnnxSpokenLanguageIdentificationConfig(
                whisper: sherpaOnnxSpokenLanguageIdentificationWhisperConfig(
                    encoder: path(m.lid, "tiny-encoder.int8.onnx"),
                    decoder: path(m.lid, "tiny-decoder.int8.onnx")),
                numThreads: 2)
            slid = SherpaOnnxSpokenLanguageIdentificationWrapper(config: &cfg)
        }
        return slid!.decode(samples: samples, sampleRate: SR).lang
    }

    /// Sentence case and a closing stop for recogniser text that has none (VI gipformer writes capitals).
    static func finish(_ raw: String, lang: String) -> String {
        var t = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            .replacingOccurrences(of: "\\s+", with: " ", options: .regularExpression)
        if t.isEmpty { return t }
        let letters = t.filter { $0.isLetter }
        if letters.count >= 2 && letters.filter({ $0.isUppercase }).count * 10 >= letters.count * 8 { t = t.lowercased() }
        if lang == "vi" || lang == "en" {
            t = t.prefix(1).uppercased() + t.dropFirst()
            if let last = t.last, !".?!…".contains(last) { t += "." }
        }
        return t
    }
}

/// Model voices: Supertonic 3 for vi / en / ko (one model), MeloTTS for zh. Optional on iOS:
/// without them the engine speaks with Apple's system voices.
final class ModelTts {
    private let m: Models
    private let threads: Int
    private var supertonic: SherpaOnnxOfflineTtsWrapper?
    private var melo: SherpaOnnxOfflineTtsWrapper?
    private let lock = NSLock()

    init(_ m: Models, threads: Int) {
        self.m = m
        self.threads = threads
    }

    func available(_ lang: String) -> Bool { lang == "zh" ? m.hasMelo : m.hasSupertonic }

    private func engine(_ lang: String) -> SherpaOnnxOfflineTtsWrapper {
        lock.lock(); defer { lock.unlock() }
        if lang == "zh" {
            if let e = melo { return e }
            let dir = m.ttsMelo
            let fsts = ["phone.fst", "date.fst", "number.fst", "new_heteronym.fst"]
                .map { dir.appendingPathComponent($0).path }
                .filter { FileManager.default.fileExists(atPath: $0) }
                .joined(separator: ",")
            var cfg = sherpaOnnxOfflineTtsConfig(
                model: sherpaOnnxOfflineTtsModelConfig(
                    vits: sherpaOnnxOfflineTtsVitsModelConfig(
                        model: dir.appendingPathComponent("model.onnx").path,
                        lexicon: dir.appendingPathComponent("lexicon.txt").path,
                        tokens: dir.appendingPathComponent("tokens.txt").path),
                    numThreads: threads),
                ruleFsts: fsts, maxNumSentences: 1)
            let e = SherpaOnnxOfflineTtsWrapper(config: &cfg)
            melo = e
            return e
        }
        if let e = supertonic { return e }
        let d = m.ttsSupertonic
        var cfg = sherpaOnnxOfflineTtsConfig(
            model: sherpaOnnxOfflineTtsModelConfig(
                numThreads: threads,
                supertonic: sherpaOnnxOfflineTtsSupertonicModelConfig(
                    durationPredictor: d.appendingPathComponent("duration_predictor.int8.onnx").path,
                    textEncoder: d.appendingPathComponent("text_encoder.int8.onnx").path,
                    vectorEstimator: d.appendingPathComponent("vector_estimator.int8.onnx").path,
                    vocoder: d.appendingPathComponent("vocoder.int8.onnx").path,
                    ttsJson: d.appendingPathComponent("tts.json").path,
                    unicodeIndexer: d.appendingPathComponent("unicode_indexer.bin").path,
                    voiceStyle: d.appendingPathComponent("voice.bin").path)),
            maxNumSentences: 1)
        let e = SherpaOnnxOfflineTtsWrapper(config: &cfg)
        supertonic = e
        return e
    }

    func warm(_ lang: String) { _ = engine(lang) }

    /// Mono float samples and their sample rate, edges trimmed like the laptop (trim_edges).
    func synth(_ text: String, lang: String) -> ([Float], Int) {
        let tts = engine(lang)
        let audio: SherpaOnnxGeneratedAudioWrapper
        if lang == "zh" {
            audio = tts.generate(text: text, sid: 0, speed: 1.0)
        } else {
            let cfg = SherpaOnnxGenerationConfigSwift(speed: 1.0, sid: 0, numSteps: 5, extra: ["lang": lang])
            audio = tts.generateWithConfig(text: text, config: cfg, callback: nil, arg: nil)
        }
        let rate = Int(audio.sampleRate)
        return (ModelTts.trimEdges(audio.samples, rate: rate), rate)
    }

    static func trimEdges(_ s: [Float], rate: Int, lead: Double = 0.08, tail: Double = 0.25) -> [Float] {
        guard !s.isEmpty else { return s }
        let thr: Float = 0.01
        var a = 0
        while a < s.count && abs(s[a]) < thr { a += 1 }
        var b = s.count - 1
        while b > a && abs(s[b]) < thr { b -= 1 }
        if a >= b { return s }
        let from = max(0, a - Int(lead * Double(rate)))
        let to = min(s.count - 1, b + Int(tail * Double(rate)))
        return Array(s[from...to])
    }
}

/// Silero VAD for end-of-sentence detection and conversation segmentation.
func makeVad(_ model: URL, minSilence: Float, maxSpeech: Float) -> SherpaOnnxVoiceActivityDetectorWrapper {
    var cfg = sherpaOnnxVadModelConfig(
        sileroVad: sherpaOnnxSileroVadModelConfig(
            model: model.path, threshold: 0.5, minSilenceDuration: minSilence,
            minSpeechDuration: 0.25, windowSize: 512, maxSpeechDuration: maxSpeech),
        sampleRate: Int32(SR), numThreads: 1)
    return SherpaOnnxVoiceActivityDetectorWrapper(config: &cfg, buffer_size_in_seconds: 60)
}
