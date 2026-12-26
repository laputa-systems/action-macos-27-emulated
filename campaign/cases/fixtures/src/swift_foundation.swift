import Foundation

let input = Data("{\"b\":\"x\",\"a\":1}".utf8)
let obj = try! JSONSerialization.jsonObject(with: input)
let out = try! JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])
print("json=\(String(data: out, encoding: .utf8)!)")

let comps = URLComponents(string: "https://example.com:443/path?q=1")!
print("url_host=\(comps.host ?? "")")
print("url_port=\(comps.port ?? -1)")
print("url_path=\(comps.path)")
print("url_query=\(comps.query ?? "")")

let d = Date(timeIntervalSince1970: 0)
let f = ISO8601DateFormatter()
f.timeZone = TimeZone(identifier: "UTC")!
print("date=\(f.string(from: d))")
print("fmt=\(String(format: "%.2f", 3.14159))")
print("missing_file=\(FileManager.default.fileExists(atPath: "/f0-definitely-missing"))")
