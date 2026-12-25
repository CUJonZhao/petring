#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .work
xcrun swiftc Sources/deskpet/PetEvent.swift Tests/PetEventCheck.swift -o .work/pet-event-check
.work/pet-event-check
