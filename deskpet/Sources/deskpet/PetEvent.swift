import Foundation

// Version 1 of the gateway contract. Timestamps are UTC ISO 8601 strings.
struct PetEvent: Decodable {
    let deviceID: String
    let sequence: UInt64
    let observedAt: Date
    let expiresAt: Date
    let source: String
    let state: PetBehavior
    let confidence: Double

    enum CodingKeys: String, CodingKey {
        case deviceID = "device_id"
        case sequence
        case observedAt = "observed_at"
        case expiresAt = "expires_at"
        case source, state, confidence
    }
}

enum PetEventCodec {
    static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let text = try decoder.singleValueContainer().decode(String.self)
            let formatter = ISO8601DateFormatter()
            formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            if let date = formatter.date(from: text) { return date }
            formatter.formatOptions = [.withInternetDateTime]
            if let date = formatter.date(from: text) { return date }
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath,
                                                    debugDescription: "Invalid ISO 8601 date"))
        }
        return decoder
    }()
}

// Retained across reconnects so a replayed event cannot replace a newer state.
final class PetEventGate {
    private var lastSequence: [String: UInt64] = [:]

    func accept(_ event: PetEvent, receivedAt: Date) -> Bool {
        guard !event.deviceID.isEmpty, !event.source.isEmpty,
              event.confidence.isFinite, (0...1).contains(event.confidence),
              event.confidence >= 0.6,
              event.observedAt <= receivedAt.addingTimeInterval(30),
              event.expiresAt > receivedAt,
              event.expiresAt > event.observedAt,
              event.expiresAt.timeIntervalSince(event.observedAt) <= 60 else { return false }
        if let previous = lastSequence[event.deviceID], event.sequence <= previous { return false }
        lastSequence[event.deviceID] = event.sequence
        return true
    }
}
