import Foundation
import Network

/// A tiny HTTP/1.1 server on 127.0.0.1 only (Network.framework), the iOS twin of the tablet's
/// NanoHTTPD server: it serves the bundled web UI (web/dist) and answers its /api/... calls.
/// One request per connection (Connection: close), except the server-sent event stream.
final class LocalServer {
    struct Request {
        let method: String
        let path: String
        let query: [String: String]
        let headers: [String: String]
        let body: Data

        var json: JSON { parseJSON(body) as? JSON ?? [:] }
    }

    final class Reply {
        let conn: NWConnection
        private var sent = false

        init(_ conn: NWConnection) { self.conn = conn }

        func send(_ status: Int, type: String, body: Data, headers: [String: String] = [:], headOnly: Bool = false) {
            guard !sent else { return }
            sent = true
            var head = "HTTP/1.1 \(status) \(LocalServer.reason(status))\r\n"
            head += "Content-Type: \(type)\r\nContent-Length: \(body.count)\r\nConnection: close\r\n"
            for (k, v) in headers { head += "\(k): \(v)\r\n" }
            head += "\r\n"
            var data = Data(head.utf8)
            if !headOnly { data.append(body) }
            conn.send(content: data, completion: .contentProcessed { [conn] _ in conn.cancel() })
        }

        func json(_ obj: JSON, status: Int = 200) {
            send(status, type: "application/json; charset=utf-8", body: jsonData(obj), headers: ["Cache-Control": "no-store"])
        }

        func error(_ status: Int, _ message: String) { json(["message": message, "detail": message], status: status) }

        /// Starts an event stream; the returned client stays open until the page goes away.
        func stream() -> SseClient {
            sent = true
            let head = "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nCache-Control: no-cache\r\nConnection: keep-alive\r\nX-Accel-Buffering: no\r\n\r\n"
            conn.send(content: Data(head.utf8), completion: .contentProcessed { _ in })
            return SseClient(conn)
        }
    }

    final class SseClient {
        let conn: NWConnection
        private(set) var alive = true

        init(_ conn: NWConnection) {
            self.conn = conn
            conn.stateUpdateHandler = { [weak self] st in
                switch st {
                case .failed, .cancelled: self?.alive = false
                default: break
                }
            }
        }

        func push(_ text: String) {
            guard alive else { return }
            conn.send(content: Data(text.utf8), completion: .contentProcessed { [weak self] err in
                if err != nil { self?.alive = false; self?.conn.cancel() }
            })
        }
    }

    var handler: (Request, Reply) -> Void = { _, r in r.error(404, "not found") }
    private var listener: NWListener?
    private let queue = DispatchQueue(label: "mv.server", attributes: .concurrent)

    func start(port: UInt16) throws {
        let params = NWParameters.tcp
        params.requiredInterfaceType = .loopback
        params.allowLocalEndpointReuse = true
        let l = try NWListener(using: params, on: NWEndpoint.Port(rawValue: port)!)
        l.newConnectionHandler = { [weak self] c in self?.accept(c) }
        l.start(queue: queue)
        listener = l
    }

    func stop() {
        listener?.cancel()
        listener = nil
    }

    private func accept(_ c: NWConnection) {
        c.start(queue: queue)
        receive(c, Data())
    }

    private func receive(_ c: NWConnection, _ buffer: Data) {
        c.receive(minimumIncompleteLength: 1, maximumLength: 1 << 16) { [weak self] data, _, done, err in
            guard let self else { return }
            var buf = buffer
            if let data { buf.append(data) }
            switch LocalServer.parse(buf) {
            case .some(.some(let req)): self.handler(req, Reply(c))
            case .some(.none): Reply(c).error(400, "bad request")
            case .none:
                if done || err != nil || buf.count > 16 << 20 { c.cancel() } else { self.receive(c, buf) }
            }
        }
    }

    /// nil: need more bytes; .some(nil): malformed; .some(request): complete.
    static func parse(_ buf: Data) -> Request?? {
        guard let r = buf.range(of: Data("\r\n\r\n".utf8)) else { return nil }
        let head = String(decoding: buf[buf.startIndex..<r.lowerBound], as: UTF8.self)
        var lines = head.components(separatedBy: "\r\n")
        let first = lines.removeFirst().split(separator: " ")
        guard first.count >= 2 else { return .some(nil) }
        var headers: [String: String] = [:]
        for line in lines {
            guard let i = line.firstIndex(of: ":") else { continue }
            headers[line[..<i].lowercased()] = line[line.index(after: i)...].trimmingCharacters(in: .whitespaces)
        }
        let len = Int(headers["content-length"] ?? "0") ?? 0
        guard buf.distance(from: r.upperBound, to: buf.endIndex) >= len else { return nil }
        let body = buf.subdata(in: r.upperBound..<buf.index(r.upperBound, offsetBy: len))
        let target = String(first[1])
        let parts = target.split(separator: "?", maxSplits: 1)
        let path = String(parts[0]).removingPercentEncoding ?? String(parts[0])
        var query: [String: String] = [:]
        if parts.count > 1 {
            for kv in parts[1].split(separator: "&") {
                let p = kv.split(separator: "=", maxSplits: 1).map { String($0).removingPercentEncoding ?? String($0) }
                query[p[0]] = p.count > 1 ? p[1] : ""
            }
        }
        return .some(Request(method: String(first[0]), path: path, query: query, headers: headers, body: body))
    }

    /// Convert one inclusive HTTP byte range into a half-open slice. Handles N-M, N- and -N.
    static func byteRange(_ value: String, size: Int) -> Range<Int>? {
        guard size > 0, value.lowercased().hasPrefix("bytes=") else { return nil }
        let parts = value.dropFirst(6).split(separator: "-", omittingEmptySubsequences: false)
        guard parts.count == 2, parts.allSatisfy({ part in
            part.utf8.allSatisfy { (48...57).contains($0) }
        }) else { return nil }
        if parts[0].isEmpty {
            guard let length = Int(parts[1]), length > 0 else { return nil }
            return max(0, size - length)..<size
        }
        guard let start = Int(parts[0]), start < size else { return nil }
        if parts[1].isEmpty { return start..<size }
        guard let end = Int(parts[1]), end >= start else { return nil }
        return start..<(min(end, size - 1) + 1)
    }

    static func reason(_ s: Int) -> String {
        [200: "OK", 206: "Partial Content", 400: "Bad Request", 404: "Not Found", 409: "Conflict",
         416: "Range Not Satisfiable", 500: "Internal Server Error"][s] ?? "OK"
    }

    static func mime(_ path: String) -> String {
        switch (path as NSString).pathExtension.lowercased() {
        case "html": return "text/html; charset=utf-8"
        case "js", "mjs": return "text/javascript; charset=utf-8"
        case "css": return "text/css; charset=utf-8"
        case "svg": return "image/svg+xml"
        case "png": return "image/png"
        case "jpg", "jpeg": return "image/jpeg"
        case "json", "webmanifest": return "application/json"
        case "woff2": return "font/woff2"
        case "woff": return "font/woff"
        case "wav": return "audio/wav"
        case "mp4": return "video/mp4"
        case "wasm": return "application/wasm"
        default: return "application/octet-stream"
        }
    }
}
