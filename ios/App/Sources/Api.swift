import Foundation

/// Routes of the in-app server: the web UI from the bundle (Resources/web = web/dist), the
/// Phiên dịch API of android/.../Server.kt, and the sign-language routes (SignRoutes.swift).
final class Api {
    private let engine: Engine
    private let sign: SignRoutes
    private let webRoot: URL
    private var clients: [LocalServer.SseClient] = []
    private let clientsLock = NSLock()
    private var pending = false
    private let timerQueue = DispatchQueue(label: "mv.sse")

    init(engine: Engine, bundle: Bundle = .main) {
        self.engine = engine
        webRoot = bundle.resourceURL!.appendingPathComponent("web", isDirectory: true)
        sign = SignRoutes(assets: bundle.resourceURL!.appendingPathComponent("sign", isDirectory: true))
        engine.onChange = { [weak self] in self?.schedule() }
        engine.onMeter = { [weak self] m in self?.broadcast("meter", jsonString(m)) }
        keepAlive()
    }

    /// Coalesce bursts of changes into one "state" event every 60 ms at most.
    private func schedule() {
        timerQueue.async { [self] in
            if pending { return }
            pending = true
            timerQueue.asyncAfter(deadline: .now() + .milliseconds(60)) { [self] in
                pending = false
                broadcast("state", jsonString(engine.snapshot()))
            }
        }
    }

    private func keepAlive() {
        timerQueue.asyncAfter(deadline: .now() + 15) { [weak self] in
            guard let self else { return }
            self.each { $0.push(": keep-alive\n\n") }
            self.keepAlive()
        }
    }

    private func each(_ f: (LocalServer.SseClient) -> Void) {
        clientsLock.lock()
        clients.removeAll { !$0.alive }
        let list = clients
        clientsLock.unlock()
        list.forEach(f)
    }

    private func broadcast(_ event: String, _ data: String) {
        let msg = "event: \(event)\ndata: \(data)\n\n"
        each { $0.push(msg) }
    }

    func handle(_ req: LocalServer.Request, _ reply: LocalServer.Reply) {
        if req.path == "/api/sign/listen" || req.path == "/api/sign/listen/stop" {
            let origin = req.headers["origin"]
            guard req.method == "POST", origin == nil || origin == "http://127.0.0.1:\(Boot.port)" else {
                reply.error(400, "Yêu cầu ghi âm không hợp lệ.")
                return
            }
            if req.path.hasSuffix("/stop") {
                engine.stopSignListen()
                ok(reply)
                return
            }
            guard req.headers["content-type"]?.split(separator: ";").first == "application/json",
                  req.json.string("lang", "vi") == "vi" else {
                reply.error(400, "Hãy chọn tiếng Việt.")
                return
            }
            engine.signListen { reply.json($0) }
        } else if req.path.hasPrefix("/api/sign/") {
            sign.handle(req, reply)
        } else if req.path.hasPrefix("/api/") {
            api(req, reply)
        } else {
            serveStatic(req, reply)
        }
    }

    private func ok(_ reply: LocalServer.Reply, _ msg: String = "") { reply.json(["ok": true, "message": msg]) }

    private func api(_ req: LocalServer.Request, _ reply: LocalServer.Reply) {
        let post = req.method == "POST"
        let body = req.json
        switch req.path {
        case "/api/state": reply.json(engine.snapshot())
        case "/api/history": reply.json(engine.historyJson(after: Int(req.query["after"] ?? "0") ?? 0))
        case "/api/stream":
            let c = reply.stream()
            c.push("retry: 1000\n\nevent: state\ndata: \(jsonString(engine.snapshot()))\n\n")
            clientsLock.lock(); clients.append(c); clientsLock.unlock()
        case "/api/system": reply.json(engine.system())
        case "/api/system/reverify": ok(reply)
        case "/api/translate/record": engine.record(body.string("action", "toggle")); ok(reply)
        case "/api/translate/text":
            engine.translateText(body.string("text"), allowAutoPlay: body["auto_play"] as? Bool ?? true)
            ok(reply)
        case "/api/translate/direction": engine.chooseDirection(body["direction"] as? String); ok(reply)
        case "/api/translate/pair": engine.choosePair(body.string("pair")); ok(reply)
        case "/api/translate/stop_audio": engine.stopAudio(); ok(reply)
        case "/api/translate/cancel": engine.record("stop"); ok(reply)
        case "/api/translate/replay", "/api/translate/confirm": engine.replay(); ok(reply)
        case "/api/learn/speak":   // sign screen: read the patient's sentence aloud, untranslated
            engine.speakText(body.string("text"), lang: body.string("lang", "vi"))
            ok(reply)
        case "/api/session/reset": engine.reset(); ok(reply)
        case "/api/conversation/start": engine.startConversation(); ok(reply)
        case "/api/conversation/stop": engine.stopConversation(); ok(reply)
        case "/api/settings":
            if post { engine.settings(body) }
            ok(reply)
        case "/api/settings/translation_mode": ok(reply, "iPhone chỉ có một chế độ dịch.")
        default: reply.error(404, "Chức năng này chỉ có trên bản laptop.")
        }
    }

    private func serveStatic(_ req: LocalServer.Request, _ reply: LocalServer.Reply) {
        let rel = req.path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        let guideMedia = rel.hasPrefix("ki-hieu-vsl/") || rel == "huong-dan-quay.json"
        var file = webRoot.appendingPathComponent(rel.isEmpty ? "index.html" : rel).standardizedFileURL
        var isDir: ObjCBool = false
        // Missing media must be reported to the viewer, not served as HTML.
        if !file.path.hasPrefix(webRoot.standardizedFileURL.path)
            || !FileManager.default.fileExists(atPath: file.path, isDirectory: &isDir) || isDir.boolValue {
            if guideMedia {
                reply.error(404, "not found")
                return
            }
            file = webRoot.appendingPathComponent("index.html")
        }
        guard let data = try? Data(contentsOf: file, options: .mappedIfSafe) else {
            reply.error(404, "not found")
            return
        }
        let mutable = guideMedia || file.lastPathComponent == "index.html" || file.lastPathComponent == "huong-dan-ki-hieu.html"
        var headers = ["Cache-Control": mutable ? "no-store" : "max-age=31536000, immutable"]
        let type = LocalServer.mime(file.path)
        if guideMedia && type == "video/mp4" {
            headers["Accept-Ranges"] = "bytes"
            // WKWebView probes the MP4 header, then asks for slices while playing or seeking.
            if req.method == "GET", let value = req.headers["range"], req.headers["if-range"] == nil,
               value.lowercased().hasPrefix("bytes="), !value.contains(",") {
                guard let range = LocalServer.byteRange(value, size: data.count) else {
                    headers["Content-Range"] = "bytes */\(data.count)"
                    reply.send(416, type: type, body: Data(), headers: headers)
                    return
                }
                headers["Content-Range"] = "bytes \(range.lowerBound)-\(range.upperBound - 1)/\(data.count)"
                reply.send(206, type: type, body: data.subdata(in: range), headers: headers)
                return
            }
        }
        reply.send(200, type: type, body: data, headers: headers, headOnly: req.method == "HEAD")
    }
}
