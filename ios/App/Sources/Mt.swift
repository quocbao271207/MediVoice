import Foundation
import llama

/// HY-MT1.5-1.8B (GGUF Q4_K_M) through llama.cpp b13171 (llama.xcframework, built by
/// setup_mac.sh). Same decoding as the laptop and the tablet (src/pipeline/pairs/mt.py,
/// android/app/src/main/cpp/mt_jni.cpp): greedy, repeat penalty 1.05 over the last 64 tokens,
/// at most 256 new tokens, and a truncated answer is refused instead of served.
///
/// GPU: `gpuLayers = 99` puts every layer on the Apple GPU through Metal; 0 keeps the CPU path of
/// the tablet. Measure both on the target iPhone before choosing.
final class Mt {
    private let path: String
    private let threads: Int
    var gpuLayers: Int32 = 99
    private var model: OpaquePointer?
    private var ctx: OpaquePointer?
    private var vocab: OpaquePointer?
    private let nCtx = 1024
    private let lock = NSLock()
    private(set) var ready = false

    init(model: URL, threads: Int) {
        path = model.path
        self.threads = threads
    }

    deinit { close() }

    @discardableResult
    func load() -> Bool {
        lock.lock(); defer { lock.unlock() }
        if ready { return true }
        guard FileManager.default.fileExists(atPath: path) else { return false }
        llama_backend_init()
        var mp = llama_model_default_params()
        mp.n_gpu_layers = gpuLayers
        guard let mdl = llama_model_load_from_file(path, mp) else { return false }
        var cp = llama_context_default_params()
        cp.n_ctx = UInt32(nCtx)
        cp.n_batch = 512
        cp.n_threads = Int32(threads)
        cp.n_threads_batch = Int32(threads)
        guard let c = llama_init_from_model(mdl, cp) else {
            llama_model_free(mdl)
            return false
        }
        model = mdl
        ctx = c
        vocab = llama_model_get_vocab(mdl)
        ready = true
        return true
    }

    func close() {
        lock.lock(); defer { lock.unlock() }
        if let c = ctx { llama_free(c) }
        if let m = model { llama_model_free(m) }
        ctx = nil; model = nil; vocab = nil; ready = false
    }

    /// Translation, or nil when the model refused (cut at max tokens) or failed.
    func translate(_ text: String, src: String, tgt: String) -> String? {
        guard load() else { return nil }
        let prompt = Mt.bos + Mt.user + Mt.hyPrompt(text, src: src, tgt: tgt) + Mt.assistant
        guard let raw = generate(prompt, maxTokens: 256) else { return nil }
        let out = Mt.clean(raw)
        return out.isEmpty ? nil : out
    }

    private func generate(_ prompt: String, maxTokens: Int) -> String? {
        lock.lock(); defer { lock.unlock() }
        guard let ctx, let vocab else { return nil }
        // Tokenize with special tokens parsed and no BOS added: the template carries it.
        let len = Int32(prompt.utf8.count)
        let n = -llama_tokenize(vocab, prompt, len, nil, 0, false, true)
        guard n > 0 else { return nil }
        var toks = [llama_token](repeating: 0, count: Int(n))
        guard llama_tokenize(vocab, prompt, len, &toks, n, false, true) >= 0 else { return nil }
        guard toks.count + maxTokens + 8 <= nCtx else { return nil }

        llama_memory_clear(llama_get_memory(ctx), true)
        let smpl = llama_sampler_chain_init(llama_sampler_chain_default_params())
        defer { llama_sampler_free(smpl) }
        llama_sampler_chain_add(smpl, llama_sampler_init_penalties(llama_vocab_n_tokens(vocab), 64, 1.05, 0.0, 0.0))
        llama_sampler_chain_add(smpl, llama_sampler_init_greedy())

        let ok = toks.withUnsafeMutableBufferPointer { b in
            llama_decode(ctx, llama_batch_get_one(b.baseAddress, Int32(b.count))) == 0
        }
        guard ok else { return nil }
        var bytes: [UInt8] = []
        var finished = false
        var buf = [CChar](repeating: 0, count: 256)
        for _ in 0..<maxTokens {
            var t = llama_sampler_sample(smpl, ctx, -1)
            if llama_vocab_is_eog(vocab, t) { finished = true; break }
            let k = llama_token_to_piece(vocab, t, &buf, Int32(buf.count), 0, true)
            if k > 0 {
                bytes.append(contentsOf: buf[0..<Int(k)].map { UInt8(bitPattern: $0) })
            } else if k < 0 {
                var big = [CChar](repeating: 0, count: Int(-k))
                let k2 = llama_token_to_piece(vocab, t, &big, Int32(big.count), 0, true)
                if k2 > 0 { bytes.append(contentsOf: big[0..<Int(k2)].map { UInt8(bitPattern: $0) }) }
            }
            if llama_decode(ctx, llama_batch_get_one(&t, 1)) != 0 { break }
        }
        // Never serve a truncated clinical sentence (same rule as the laptop).
        guard finished else { return nil }
        return String(decoding: bytes, as: UTF8.self)
    }

    static let bos = "<｜hy_begin▁of▁sentence｜>"
    static let user = "<｜hy_User｜>"
    static let assistant = "<｜hy_Assistant｜>"
    static let namesZh = ["zh": "中文", "vi": "越南语", "ko": "韩语", "en": "英语"]
    static let namesEn = ["zh": "Chinese", "vi": "Vietnamese", "ko": "Korean", "en": "English"]

    static func hyPrompt(_ text: String, src: String, tgt: String) -> String {
        if src == "zh" || tgt == "zh" {
            return "将以下文本翻译为\(namesZh[tgt] ?? tgt)，注意只需要输出翻译后的结果，不要额外解释：\n\n\(text)"
        }
        return "Translate the following segment into \(namesEn[tgt] ?? tgt), without additional explanation.\n\n\(text)"
    }

    static func clean(_ raw: String) -> String {
        var t = raw.replacingOccurrences(of: "<think>[\\s\\S]*?</think>", with: "", options: .regularExpression)
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if t.hasPrefix("<target>") && t.hasSuffix("</target>") {
            t = String(t.dropFirst(8).dropLast(9)).trimmingCharacters(in: .whitespacesAndNewlines)
        }
        let quotes: [Character: Character] = ["\"": "\"", "'": "'", "“": "”", "「": "」"]
        if t.count >= 2, let f = t.first, let l = t.last, quotes[f] == l {
            t = String(t.dropFirst().dropLast()).trimmingCharacters(in: .whitespacesAndNewlines)
        }
        return (t.components(separatedBy: "\n\n").first ?? t).trimmingCharacters(in: .whitespacesAndNewlines)
    }
}
