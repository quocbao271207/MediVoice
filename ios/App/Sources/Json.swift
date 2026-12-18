import Foundation

/// Small helpers for the JSON the web UI reads (src/web/backend.py snapshot() on the laptop,
/// android/Engine.kt on the tablet). Values are [String: Any] with NSNull for null.
typealias JSON = [String: Any]

let null = NSNull()

func orNull(_ v: Any?) -> Any { v ?? NSNull() }

// Parameters are typed JSON (not Any) so heterogeneous dictionary literals type-check at call sites.
func jsonData(_ obj: JSON) -> Data {
    (try? JSONSerialization.data(withJSONObject: obj, options: [])) ?? Data("{}".utf8)
}

func jsonString(_ obj: JSON) -> String {
    String(decoding: jsonData(obj), as: UTF8.self)
}

func parseJSON(_ data: Data) -> Any? {
    data.isEmpty ? nil : try? JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed])
}

extension Dictionary where Key == String, Value == Any {
    func string(_ k: String, _ fallback: String = "") -> String { self[k] as? String ?? fallback }
    func bool(_ k: String, _ fallback: Bool) -> Bool { self[k] as? Bool ?? fallback }
    func has(_ k: String) -> Bool { self[k] != nil && !(self[k] is NSNull) }
}

func nowMs() -> Int64 { Int64(Date().timeIntervalSince1970 * 1000) }

func clock() -> String {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.dateFormat = "HH:mm:ss"
    return f.string(from: Date())
}
