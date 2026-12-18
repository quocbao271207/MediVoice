import Foundation

/// This installer ships the model directory in the application bundle.
struct Models {
    let root: URL

    static var documents: Models {
        if let folder = Bundle.main.url(forResource: "models", withExtension: nil) {
            return Models(root: folder)
        }
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        return Models(root: docs.appendingPathComponent("models", isDirectory: true))
    }

    func f(_ rel: String) -> URL { root.appendingPathComponent(rel) }

    var vad: URL { f("vad/silero_vad.onnx") }
    var asrVi: URL { f("asr/gipformer-65m-rnnt-int8") }        // VI: gipformer 65M RNN-T int8
    var asrEn: URL { f("asr/parakeet-tdt-0.6b-v2-int8") }      // EN: Parakeet TDT 0.6B v2 int8
    var asrSense: URL { f("asr/sense-voice-int8") }            // ZH / KO: SenseVoice small int8
    var lid: URL { f("lid/whisper-tiny") }                     // language ID for Hội thoại
    var mt: URL { f("mt/HY-MT1.5-1.8B-Q4_K_M.gguf") }           // all pairs on the phone
    var ttsSupertonic: URL { f("tts/supertonic-3") }           // optional: vi, en, ko model voice
    var ttsMelo: URL { f("tts/vits-melo-tts-zh_en") }          // optional: zh model voice

    /// Needed for speech in / translation. Without them the app still opens: sign language,
    /// typed input with system voices and the UI work, and the banner names what is missing.
    var required: [URL] {
        [
            vad,
            asrVi.appendingPathComponent("encoder.int8.onnx"), asrVi.appendingPathComponent("decoder.onnx"),
            asrVi.appendingPathComponent("joiner.int8.onnx"), asrVi.appendingPathComponent("tokens.txt"),
            asrEn.appendingPathComponent("encoder.int8.onnx"), asrEn.appendingPathComponent("decoder.int8.onnx"),
            asrEn.appendingPathComponent("joiner.int8.onnx"), asrEn.appendingPathComponent("tokens.txt"),
            asrSense.appendingPathComponent("model.int8.onnx"), asrSense.appendingPathComponent("tokens.txt"),
            lid.appendingPathComponent("tiny-encoder.int8.onnx"), lid.appendingPathComponent("tiny-decoder.int8.onnx"),
            mt,
        ]
    }

    func exists(_ url: URL) -> Bool { FileManager.default.fileExists(atPath: url.path) }

    func missing() -> [String] {
        required.filter { !exists($0) }.map { relative($0) }
    }

    var hasMt: Bool { exists(mt) }
    var hasAsr: Bool { missing().allSatisfy { $0.hasPrefix("mt/") } }
    var hasSupertonic: Bool {
        exists(ttsSupertonic.appendingPathComponent("voice.bin")) && exists(ttsSupertonic.appendingPathComponent("tts.json"))
    }
    var hasMelo: Bool { exists(ttsMelo.appendingPathComponent("model.onnx")) && exists(ttsMelo.appendingPathComponent("lexicon.txt")) }

    func relative(_ url: URL) -> String {
        let r = root.standardizedFileURL.path
        let p = url.standardizedFileURL.path
        return p.hasPrefix(r) ? String(p.dropFirst(r.count + 1)) : p
    }

    func sizeMB(_ url: URL) -> Int {
        let fm = FileManager.default
        var isDir: ObjCBool = false
        guard fm.fileExists(atPath: url.path, isDirectory: &isDir) else { return 0 }
        if !isDir.boolValue {
            return Int(((try? fm.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.int64Value ?? 0) / (1024 * 1024))
        }
        var total: Int64 = 0
        if let e = fm.enumerator(at: url, includingPropertiesForKeys: [.fileSizeKey]) {
            for case let f as URL in e {
                total += Int64((try? f.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0)
            }
        }
        return Int(total / (1024 * 1024))
    }

    /// Creates Documents/models so it shows up in Finder before the first copy.
    func ensureFolder() {
        guard !root.path.hasPrefix(Bundle.main.bundleURL.path + "/") else { return }
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let note = root.appendingPathComponent("CHEP_MODEL_VAO_DAY.txt")
        if !exists(note) {
            let text = "Chép nội dung thư mục models/ của MediVoice_iOS vào đây (giữ nguyên các thư mục con), rồi mở lại app.\n"
            try? text.write(to: note, atomically: true, encoding: .utf8)
        }
    }
}
