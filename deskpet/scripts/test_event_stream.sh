#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .work
port=18765
mode=${1:-drop}
if [[ "$mode" == watchdog ]]; then
    gateway_options=(--pause-after 2)
elif [[ "$mode" == faults ]]; then
    gateway_options=(--faults --interval 0.6)
else
    gateway_options=(--drop-after 2)
fi
xcrun swiftc Sources/deskpet/PetEvent.swift Sources/deskpet/PetEventStream.swift \
    Tests/PetEventStreamCheck.swift -o .work/pet-event-stream-check
python3 scripts/mock_gateway.py --port "$port" "${gateway_options[@]}" > .work/mock-gateway-check.log 2>&1 &
gateway_pid=$!
trap 'kill "$gateway_pid" 2>/dev/null || true' EXIT
sleep 0.5
.work/pet-event-stream-check "$port" "$mode"
