import Darwin
import Foundation

private let serviceName = "com.prakashjoshipax.VoiceInk.RefineXPC"
private let maxFrame = 2_000_000

// VoiceInk 2.30's bundled service exchanges JSON encoded into NSData.
@objc protocol RefineXPCProtocol {
    func prepare(_ request: NSData, withReply reply: @escaping (NSError?) -> Void)
    func enhance(_ request: NSData, withReply reply: @escaping (NSData?, NSError?) -> Void)
    func shutdown(withReply reply: @escaping () -> Void)
}

private struct RefineRequest: Encodable {
    let requestID = UUID()
    let modelDirectoryPath: String
    let systemPrompt: String
    let transcript: String?
}

private struct RefineResponse: Decodable {
    let requestID: UUID
    let output: String
}

private struct Request: Decodable {
    let cmd: String?
    let transcript: String?
    let systemPrompt: String?
}

private struct Response: Encodable {
    var output: String? = nil
    var error: String? = nil
    var pid: Int32? = nil
}

private struct DaemonError: LocalizedError {
    let message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

// The per-call XPC error handler and reply can race.
private final class PendingReply {
    private let lock = NSLock()
    private let ready = DispatchSemaphore(value: 0)
    private var result: Result<Data, Error>?

    func finish(_ value: Result<Data, Error>) {
        lock.lock()
        defer { lock.unlock() }
        guard result == nil else { return }
        result = value
        ready.signal()
    }

    func wait() throws -> Data {
        guard ready.wait(timeout: .now() + 55) == .success else {
            throw DaemonError("VoiceInk RefineXPC timed out")
        }
        lock.lock()
        defer { lock.unlock() }
        guard let result else { throw DaemonError("VoiceInk RefineXPC reply missing") }
        return try result.get()
    }
}

private final class RefineBridge {
    private let connection = NSXPCConnection(serviceName: serviceName)
    private let model: String

    init(model: String) {
        self.model = model
        connection.remoteObjectInterface = NSXPCInterface(with: RefineXPCProtocol.self)
        connection.resume()
    }

    deinit { connection.invalidate() }

    private func call(_ send: (RefineXPCProtocol, PendingReply) -> Void) throws -> Data {
        let reply = PendingReply()
        guard let proxy = connection.remoteObjectProxyWithErrorHandler({ error in
            reply.finish(.failure(error))
        }) as? RefineXPCProtocol else {
            throw DaemonError("VoiceInk RefineXPC proxy unavailable")
        }
        send(proxy, reply)
        return try reply.wait()
    }

    func prepare(prompt: String) throws {
        let request = RefineRequest(modelDirectoryPath: model, systemPrompt: prompt, transcript: nil)
        let data = try JSONEncoder().encode(request) as NSData
        _ = try call { proxy, reply in
            proxy.prepare(data, withReply: { error in
                if let error { reply.finish(.failure(error)) }
                else { reply.finish(.success(Data())) }
            })
        }
    }

    func enhance(prompt: String, transcript: String) throws -> String {
        let request = RefineRequest(modelDirectoryPath: model, systemPrompt: prompt, transcript: transcript)
        let data = try JSONEncoder().encode(request) as NSData
        let response = try call { proxy, reply in
            proxy.enhance(data, withReply: { output, error in
                if let error { reply.finish(.failure(error)) }
                else if let output { reply.finish(.success(output as Data)) }
                else { reply.finish(.failure(DaemonError("VoiceInk RefineXPC returned no response"))) }
            })
        }
        let result = try JSONDecoder().decode(RefineResponse.self, from: response)
        guard result.requestID == request.requestID else {
            throw DaemonError("VoiceInk RefineXPC request ID mismatch")
        }
        return result.output
    }
}

private func readFrame(_ fd: Int32) throws -> Data? {
    var frame = Data()
    var buffer = [UInt8](repeating: 0, count: 8192)
    let deadline = DispatchTime.now() + 2
    while DispatchTime.now() < deadline {
        let count = buffer.withUnsafeMutableBytes { recv(fd, $0.baseAddress, $0.count, 0) }
        if count == 0 && frame.isEmpty { return nil }
        if count < 0 && errno == EINTR { continue }
        guard count > 0 else { throw DaemonError("incomplete request frame") }
        let bytes = buffer.prefix(count)
        let part = bytes.prefix { $0 != 10 }
        guard frame.count + part.count < maxFrame else {
            throw DaemonError("request frame exceeds the local limit")
        }
        frame.append(contentsOf: part)
        if part.count < count { return frame }
    }
    throw DaemonError("request frame timed out")
}

private func writeResponse(_ fd: Int32, _ response: Response) {
    guard var data = try? JSONEncoder().encode(response) else { return }
    data.append(10)
    guard data.count <= maxFrame else {
        writeResponse(fd, Response(error: "response frame exceeds the local limit"))
        return
    }
    data.withUnsafeBytes { bytes in
        guard let start = bytes.baseAddress else { return }
        var offset = 0
        while offset < bytes.count {
            let count = send(fd, start + offset, bytes.count - offset, 0)
            if count < 0 && errno == EINTR { continue }
            guard count > 0 else { break }
            offset += count
        }
    }
}

private func serve(_ client: Int32, bridge: RefineBridge, prompt: String) -> Bool {
    defer { close(client) }
    var noSignal: Int32 = 1
    setsockopt(client, SOL_SOCKET, SO_NOSIGPIPE, &noSignal, socklen_t(MemoryLayout<Int32>.size))
    var timeout = timeval(tv_sec: 1, tv_usec: 0)
    for option in [SO_RCVTIMEO, SO_SNDTIMEO] {
        setsockopt(client, SOL_SOCKET, option, &timeout, socklen_t(MemoryLayout<timeval>.size))
    }
    do {
        guard let frame = try readFrame(client) else { return true }
        let request = try JSONDecoder().decode(Request.self, from: frame)
        switch request.cmd {
        case "ping":
            writeResponse(client, Response(output: "pong", pid: getpid()))
        case "shutdown":
            writeResponse(client, Response(output: "bye", pid: getpid()))
            return false
        case nil:
            guard let transcript = request.transcript, !transcript.isEmpty else {
                throw DaemonError("missing transcript")
            }
            let output = try bridge.enhance(prompt: request.systemPrompt ?? prompt, transcript: transcript)
            writeResponse(client, Response(output: output))
        default:
            throw DaemonError("unknown daemon command")
        }
    } catch {
        writeResponse(client, Response(error: error.localizedDescription))
    }
    return true
}

private func run(model: String, promptFile: String, path: String) throws {
    var address = sockaddr_un()
    let pathBytes = Array(path.utf8CString)
    guard pathBytes.count <= MemoryLayout.size(ofValue: address.sun_path) else {
        throw DaemonError("Unix socket path is too long")
    }
    address.sun_family = sa_family_t(AF_UNIX)
    address.sun_len = UInt8(MemoryLayout<sockaddr_un>.size)
    withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: pathBytes.map(UInt8.init(bitPattern:))) }

    let prompt = try String(contentsOfFile: promptFile, encoding: .utf8)
    let bridge = RefineBridge(model: model)
    try bridge.prepare(prompt: prompt)

    umask(0o077)
    let server = socket(AF_UNIX, SOCK_STREAM, 0)
    guard server >= 0 else { throw DaemonError("cannot create Unix socket") }
    defer { close(server) }
    let addressLength = socklen_t(address.sun_len)
    let bound = withUnsafePointer(to: &address) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
            bind(server, $0, addressLength)
        }
    }
    guard bound == 0 else { throw DaemonError("cannot bind Unix socket: \(String(cString: strerror(errno)))") }
    defer { unlink(path) }
    guard listen(server, 16) == 0 else { throw DaemonError("cannot listen on Unix socket") }

    let idle = Int32(ProcessInfo.processInfo.environment["VOICEINK_QWEN_IDLE_SECONDS"] ?? "") ?? 900
    let idleMillis = min(max(idle, 1), 86_400) * 1000
    var pollFD = pollfd(fd: server, events: Int16(POLLIN), revents: 0)
    while true {
        let status = poll(&pollFD, 1, idleMillis)
        if status == 0 { return }
        if status < 0 && errno == EINTR { continue }
        guard status > 0, pollFD.revents & Int16(POLLIN) != 0 else {
            throw DaemonError("Unix socket poll failed")
        }
        let client = accept(server, nil, nil)
        if client >= 0, !serve(client, bridge: bridge, prompt: prompt) { return }
    }
}

@main struct QwenDaemon {
    static func main() {
        let args = CommandLine.arguments
        guard args.count == 4 else {
            fputs("Usage: QwenDaemon MODEL_DIRECTORY PROMPT_FILE SOCKET_PATH\n", stderr)
            exit(2)
        }
        do {
            try run(model: args[1], promptFile: args[2], path: args[3])
        } catch {
            fputs("Qwen daemon: \(error.localizedDescription)\n", stderr)
            exit(1)
        }
    }
}
