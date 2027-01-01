import Foundation

enum PetBehavior: String, Decodable {
    case idle, rest, active, walk, drink, bark, unknown
}

@main
@MainActor
enum PetEventStreamCheck {
    static func main() async throws {
        guard CommandLine.arguments.count == 3,
              let port = Int(CommandLine.arguments[1]),
              let url = URL(string: "ws://127.0.0.1:\(port)/events") else {
            fatalError("Expected local port and test mode")
        }
        let mode = CommandLine.arguments[2]
        let watchdogMode = mode == "watchdog"
        let stream = PetEventStream()
        var received = 0
        var disconnected = 0
        var ignored = 0
        var malformed = 0
        var leaked = 0
        stream.onEvent = { event, _ in
            received += 1
            if event.source == "fault" { leaked += 1 }
        }
        stream.onStatus = { status in
            if status.contains("忽略") { ignored += 1 }
            if status.contains("格式错误") { malformed += 1 }
        }
        stream.onUnavailable = { disconnected += 1 }
        stream.connect(to: url)
        try await Task.sleep(nanoseconds: watchdogMode ? 28_000_000_000 : 8_000_000_000)
        stream.disconnect()
        if mode == "faults" {
            precondition(leaked == 0, "A faulty event reached the pet")
            precondition(ignored >= 3 && malformed >= 1, "The faulty events were not delivered")
            precondition(received >= 3, "Good events stopped after a faulty one")
            precondition(disconnected == 0, "A faulty event broke the connection")
            print("Stream faults check passed (\(received) good, \(ignored) ignored, \(malformed) malformed)")
            return
        }
        precondition(received >= 3, "Reconnect did not deliver a third event")
        precondition(disconnected >= 1, "Socket closure was not observed")
        print("Stream \(watchdogMode ? "watchdog" : "reconnect") check passed (\(received) events)")
    }
}
