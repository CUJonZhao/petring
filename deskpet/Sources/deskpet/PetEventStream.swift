import Foundation

@MainActor
final class PetEventStream {
    var onEvent: (@MainActor (PetEvent, Date) -> Void)?
    var onStatus: (@MainActor (String) -> Void)?
    var onUnavailable: (@MainActor () -> Void)?

    private var task: URLSessionWebSocketTask?
    private var url: URL?
    private var retryTask: Task<Void, Never>?
    private var watchdogTask: Task<Void, Never>?
    private var generation = 0
    private var retryDelay: UInt64 = 1
    private let gate = PetEventGate()

    func connect(to url: URL) {
        disconnect()
        self.url = url
        retryDelay = 1
        start()
    }

    func disconnect() {
        generation += 1
        url = nil
        retryTask?.cancel()
        retryTask = nil
        watchdogTask?.cancel()
        watchdogTask = nil
        task?.cancel(with: .goingAway, reason: nil)
        task = nil
    }

    private func start() {
        guard let url else { return }
        generation += 1
        let currentGeneration = generation
        let socket = URLSession.shared.webSocketTask(with: url)
        task = socket
        socket.resume()
        onStatus?("连接中，等待事件")
        receive(from: socket, generation: currentGeneration)
        armWatchdog(for: socket, generation: currentGeneration)
    }

    private func receive(from socket: URLSessionWebSocketTask, generation currentGeneration: Int) {
        socket.receive { [weak self] result in
            Task { @MainActor [weak self] in
                guard let self, self.generation == currentGeneration, self.task === socket else { return }
                switch result {
                case .success(let message):
                    let data: Data
                    switch message {
                    case .string(let text): data = Data(text.utf8)
                    case .data(let bytes): data = bytes
                    @unknown default:
                        self.receive(from: socket, generation: currentGeneration)
                        return
                    }
                    if let event = try? PetEventCodec.decoder.decode(PetEvent.self, from: data) {
                        let receivedAt = Date()
                        if self.gate.accept(event, receivedAt: receivedAt) {
                            self.retryDelay = 1
                            self.onEvent?(event, receivedAt)
                            self.onStatus?("已连接，接收事件中")
                            self.armWatchdog(for: socket, generation: currentGeneration)
                        } else {
                            self.onStatus?("已连接，忽略无效或过期事件")
                        }
                    } else {
                        self.onStatus?("事件格式错误，请检查网关 JSON")
                    }
                    self.receive(from: socket, generation: currentGeneration)
                case .failure(let error):
                    self.scheduleRetry(after: error.localizedDescription)
                }
            }
        }
    }

    private func armWatchdog(for socket: URLSessionWebSocketTask, generation currentGeneration: Int) {
        watchdogTask?.cancel()
        watchdogTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 20_000_000_000)
            guard !Task.isCancelled, let self,
                  self.generation == currentGeneration, self.task === socket else { return }
            self.scheduleRetry(after: "20 秒没有有效事件")
        }
    }

    private func scheduleRetry(after reason: String) {
        guard url != nil else { return }
        generation += 1
        task?.cancel(with: .goingAway, reason: nil)
        task = nil
        watchdogTask?.cancel()
        watchdogTask = nil
        retryTask?.cancel()
        let delay = retryDelay
        retryDelay = min(retryDelay * 2, 30)
        onUnavailable?()
        onStatus?("连接中断：\(reason)；\(delay) 秒后重试")
        let currentGeneration = generation
        retryTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: delay * 1_000_000_000)
            guard !Task.isCancelled, let self, self.generation == currentGeneration else { return }
            self.retryTask = nil
            self.start()
        }
    }
}
