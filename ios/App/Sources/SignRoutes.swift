import Foundation

/// Sign-language routes (/api/sign/*), port of src/web/sign_routes.py.
///
/// Recognition runs inside the web view (web/src/sign/: MediaPipe hand + pose landmarks, our
/// features, then the trained VSL / ASL ONNX classifiers through ONNX Runtime Web). This side
/// serves those runtimes and models from the app bundle (Resources/sign, offline) and keeps the
/// examples a signer taught on this device in Documents/sign_templates/<pack>.json.
///
/// Next step (docs/KE_HOACH_IOS.md): a native Core ML path for the classifier so it can use the
/// Neural Engine; the web path stays as the reference and fallback.
final class SignRoutes {
    private let assetsRoot: URL
    private let store: URL
    private let lock = NSLock()
    /// The simple sets (<pack>_basic.onnx), the only models the app uses since 16/12/2026.
    static let packsWithModels = ["vsl_basic", "asl_basic"]
    static let required = ["hand_landmarker.task", "wasm/vision_wasm_internal.js", "wasm/vision_wasm_internal.wasm"]
    static let maxPerPack = 6000

    /// Served names -> path under Resources/sign. Nothing else is reachable.
    private let assets: [String: String] = {
        var a = [
            "hand_landmarker.task": "hand_landmarker.task",
            "pose_landmarker_lite.task": "pose_landmarker_lite.task",
            "wasm/vision_wasm_internal.js": "wasm/vision_wasm_internal.js",
            "wasm/vision_wasm_internal.wasm": "wasm/vision_wasm_internal.wasm",
            "ort/ort-wasm-simd-threaded.wasm": "ort/ort-wasm-simd-threaded.wasm",
            "ort/ort-wasm-simd-threaded.mjs": "ort/ort-wasm-simd-threaded.mjs",
        ]
        for p in SignRoutes.packsWithModels {
            a["model/\(p).onnx"] = "model/\(p).onnx"
            a["model/\(p).json"] = "model/\(p).json"
        }
        return a
    }()

    init(assets: URL) {
        assetsRoot = assets
        store = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("sign_templates", isDirectory: true)
    }

    private func present(_ name: String) -> Bool {
        guard let rel = assets[name] else { return false }
        return FileManager.default.fileExists(atPath: assetsRoot.appendingPathComponent(rel).path)
    }

    private func validPack(_ p: String) -> Bool { p.range(of: "^[a-z][a-z0-9_-]{1,23}$", options: .regularExpression) != nil }

    private func file(_ pack: String) -> URL { store.appendingPathComponent("\(pack).json") }

    private func load(_ pack: String) -> [JSON] {
        guard let data = try? Data(contentsOf: file(pack)), let obj = parseJSON(data) else { return [] }
        if let list = obj as? [JSON] { return list }
        return (obj as? JSON)?["templates"] as? [JSON] ?? []
    }

    private func save(_ pack: String, _ items: [JSON]) {
        try? FileManager.default.createDirectory(at: store, withIntermediateDirectories: true)
        try? jsonData(["pack": pack, "templates": items]).write(to: file(pack), options: .atomic)
    }

    private func packs() -> JSON {
        var out = JSON()
        let files = (try? FileManager.default.contentsOfDirectory(at: store, includingPropertiesForKeys: nil)) ?? []
        for f in files where f.pathExtension == "json" {
            let p = f.deletingPathExtension().lastPathComponent
            if validPack(p) { out[p] = load(p).count }
        }
        return out
    }

    /// Light check of one taught example (the laptop's clean_template is stricter: it also
    /// bounds frame and point counts). The concept and frames must be present.
    private func clean(_ raw: Any?) -> JSON? {
        guard var t = raw as? JSON, let concept = t["concept"] as? String,
              concept.range(of: "^[A-Za-z0-9_.:-]{1,64}$", options: .regularExpression) != nil,
              let frames = t["frames"] as? [Any], !frames.isEmpty, frames.count <= 160 else { return nil }
        if (t["id"] as? String)?.isEmpty ?? true { t["id"] = String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16)).lowercased() }
        return t
    }

    func handle(_ req: LocalServer.Request, _ reply: LocalServer.Reply) {
        let path = req.path
        if path == "/api/sign/status" {
            let present = Dictionary(uniqueKeysWithValues: assets.keys.map { ($0, self.present($0)) })
            let missing = SignRoutes.required.filter { !(present[$0] ?? false) }
            reply.json([
                "ok": missing.isEmpty, "assets": present, "missing": missing,
                "pose": present["pose_landmarker_lite.task"] ?? false,
                "models": SignRoutes.packsWithModels.filter { (present["model/\($0).onnx"] ?? false) && (present["model/\($0).json"] ?? false) },
                "packs": packs(), "fake": false,
                "message": missing.isEmpty ? "" : "Thiếu model MediaPipe trong gói ứng dụng (\(missing.joined(separator: ", "))).",
            ])
            return
        }
        if path.hasPrefix("/api/sign/assets/") {
            let name = String(path.dropFirst("/api/sign/assets/".count))
            guard let rel = assets[name], let data = try? Data(contentsOf: assetsRoot.appendingPathComponent(rel), options: .mappedIfSafe) else {
                reply.error(404, "Thiếu \(name) trong gói ứng dụng.")
                return
            }
            reply.send(200, type: LocalServer.mime(rel), body: data, headers: ["Cache-Control": "public, max-age=86400"])
            return
        }
        // /api/sign/templates/<pack>[/<id>|/clear|/import|/export]
        let parts = path.split(separator: "/").map(String.init)   // api, sign, templates, pack, ...
        guard parts.count >= 4, parts[2] == "templates", validPack(parts[3]) else {
            reply.error(404, "not found")
            return
        }
        let pack = parts[3]
        let action = parts.count > 4 ? parts[4] : ""
        lock.lock(); defer { lock.unlock() }
        switch (req.method, action) {
        case ("GET", ""):
            reply.json(["pack": pack, "templates": load(pack)])
        case ("GET", "export"):
            let stamp: String = { let f = DateFormatter(); f.dateFormat = "yyyyMMdd-HHmm"; return f.string(from: Date()) }()
            reply.send(200, type: "application/json", body: jsonData(["format": "medivoice-sign-templates", "version": 1, "pack": pack, "templates": load(pack)]),
                       headers: ["Content-Disposition": "attachment; filename=\"mau_ki_hieu_\(pack)_\(stamp).json\""])
        case ("POST", ""):
            let body = req.json
            let raw: [Any] = (body["templates"] as? [Any]) ?? [body["template"]].compactMap { $0 }
            let clean = raw.prefix(200).compactMap { self.clean($0) }
            guard !clean.isEmpty else { reply.error(400, "Không có mẫu để lưu."); return }
            var items = load(pack)
            guard items.count + clean.count <= SignRoutes.maxPerPack else {
                reply.error(409, "Đã đủ \(SignRoutes.maxPerPack) mẫu cho ngôn ngữ này; xoá bớt trước.")
                return
            }
            items.append(contentsOf: clean)
            save(pack, items)
            reply.json(["ok": true, "ids": clean.compactMap { $0["id"] as? String }, "count": items.count])
        case ("POST", "clear"):
            let concept = req.json["concept"] as? String ?? ""
            let items = load(pack)
            let keep = concept.isEmpty ? [] : items.filter { ($0["concept"] as? String) != concept }
            save(pack, keep)
            reply.json(["ok": true, "removed": items.count - keep.count, "count": keep.count])
        case ("POST", "import"):
            let body = parseJSON(req.body)
            let raw = ((body as? JSON)?["templates"] as? [Any]) ?? (body as? [Any]) ?? []
            let replace = ((body as? JSON)?["replace"] as? Bool) ?? false
            var items = replace ? [] : load(pack)
            var have = Set(items.compactMap { $0["id"] as? String })
            var added = 0, bad = 0
            for t in raw {
                guard let c = clean(t) else { bad += 1; continue }
                let id = c["id"] as? String ?? ""
                if have.contains(id) { continue }
                if items.count >= SignRoutes.maxPerPack { break }
                items.append(c); have.insert(id); added += 1
            }
            save(pack, items)
            reply.json(["ok": true, "added": added, "skipped_invalid": bad, "count": items.count])
        case ("DELETE", let id) where !id.isEmpty:
            let items = load(pack)
            let keep = items.filter { ($0["id"] as? String) != id }
            if keep.count == items.count { reply.error(404, "Không tìm thấy mẫu này."); return }
            save(pack, keep)
            reply.json(["ok": true, "count": keep.count])
        default:
            reply.error(404, "not found")
        }
    }
}
