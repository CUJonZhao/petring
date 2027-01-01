import Foundation

// Compiled with the production PetEvent.swift when XCTest is unavailable in CLT.
enum PetBehavior: String, Decodable {
    case idle, rest, active, walk, drink, bark, unknown
}

@main
enum PetEventCheck {
    static func main() throws {
        let now = ISO8601DateFormatter().date(from: "2026-11-07T16:00:00Z")!
        let gate = PetEventGate()
        func event(sequence: UInt64 = 10, observed: String = "2026-11-07T15:59:59.000Z",
                   expires: String = "2026-11-07T16:00:14.000Z",
                   confidence: String = "0.9") throws -> PetEvent {
            let json = """
            {"device_id":"delta-1","sequence":\(sequence),"observed_at":"\(observed)",
             "expires_at":"\(expires)","source":"collar","state":"walk",
             "confidence":\(confidence)}
            """
            return try PetEventCodec.decoder.decode(PetEvent.self, from: Data(json.utf8))
        }

        func check(_ value: Bool) { precondition(value) }
        check(!gate.accept(try event(expires: "2026-11-07T16:00:00Z"), receivedAt: now))
        check(!gate.accept(try event(observed: "2026-11-07T16:00:31Z"), receivedAt: now))
        check(!gate.accept(try event(observed: "2026-11-07T15:58:00Z"), receivedAt: now))
        check(!gate.accept(try event(confidence: "0.59"), receivedAt: now))
        check(gate.accept(try event(), receivedAt: now))
        check(!gate.accept(try event(), receivedAt: now))
        check(!gate.accept(try event(sequence: 9), receivedAt: now))
        check(gate.accept(try event(sequence: 11), receivedAt: now))

        let legacy = Data(#"{"state":"walk","confidence":0.9,"timestamp":"2026-11-07T16:00:00Z"}"#.utf8)
        precondition((try? PetEventCodec.decoder.decode(PetEvent.self, from: legacy)) == nil)
        print("Event protocol checks passed")
    }
}
