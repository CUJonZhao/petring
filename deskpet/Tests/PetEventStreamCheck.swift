import Foundation

enum PetBehavior: String, Decodable {
    case idle, rest, walk, drink, bark, unknown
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
        let watchdogMode = CommandLine.arguments[2] == "watchdog"
        let stream = PetEventStream()
        var received = 0
        var disconnected = 0
        stream.onEvent = { _, _ in received += 1 }
        stream.onUnavailable = { disconnected += 1 }
        stream.connect(to: url)
        try await Task.sleep(nanoseconds: watchdogMode ? 28_000_000_000 : 8_000_000_000)
        stream.disconnect()
        precondition(received >= 3, "Reconnect did not deliver a third event")
        precondition(disconnected >= 1, "Socket closure was not observed")
        print("Stream \(watchdogMode ? "watchdog" : "reconnect") check passed (\(received) events)")
    }
}
