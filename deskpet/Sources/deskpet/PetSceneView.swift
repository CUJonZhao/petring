import AppKit
import SceneKit
import SwiftUI

struct PetSceneView: NSViewRepresentable {
    let behavior: PetBehavior
    let modelURL: URL?
    let builtInModel: BuiltInPetModel
    /// Changes each time the control panel asks to see one of the occasional motions.
    var extraRequest: PetExtraRequest?

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> SCNView {
        let view = SCNView()
        view.backgroundColor = .clear
        view.allowsCameraControl = false
        view.autoenablesDefaultLighting = false
        view.rendersContinuously = true
        context.coordinator.load(into: view, modelURL: modelURL, builtInModel: builtInModel)
        context.coordinator.extraRequest = extraRequest
        context.coordinator.animate(behavior)
        return view
    }

    func updateNSView(_ view: SCNView, context: Context) {
        if context.coordinator.loadedModelURL != modelURL ||
            context.coordinator.loadedBuiltInModel != builtInModel {
            context.coordinator.load(into: view, modelURL: modelURL, builtInModel: builtInModel)
        }
        if context.coordinator.extraRequest != extraRequest {
            context.coordinator.extraRequest = extraRequest
            if let extraRequest { context.coordinator.show(extraRequest.extra) }
        }
        context.coordinator.animate(behavior)
    }

    final class Coordinator {
        var loadedModelURL: URL?
        var loadedBuiltInModel: BuiltInPetModel?
        var extraRequest: PetExtraRequest?
        private var lastBehavior: PetBehavior?
        private var actor = SCNNode()
        private var isRodinModel = false
        private var rodinScale: CGFloat = 1
        private enum RodinClip: String, CaseIterable {
            case walk, idle, rest, drink, bark
            // Sniff round once or twice to either side, lie down and doze off, in one take.
            case bedLeft1 = "bed_left_1"
            case bedLeft2 = "bed_left_2"
            case bedRight1 = "bed_right_1"
            case bedRight2 = "bed_right_2"
            case restOut = "rest_out"
            case bellyIn = "belly_in"
            case belly
            case bellyOut = "belly_out"
            case drinkIn = "drink_in"
            case drinkOut = "drink_out"
            case sitIn = "sit_in"
            case sit
            case sitOut = "sit_out"
            case stretch, shake, tilt

            var loops: Bool {
                switch self {
                case .walk, .idle, .rest, .belly, .drink, .bark, .sit: true
                case .bedLeft1, .bedLeft2, .bedRight1, .bedRight2, .restOut,
                     .bellyIn, .bellyOut, .drinkIn, .drinkOut, .sitIn, .sitOut,
                     .stretch, .shake, .tilt: false
                }
            }

            static let bedtime: [RodinClip] = [.bedLeft1, .bedLeft2, .bedRight1, .bedRight2]
        }
        /// A held pose, with the clips that bring Delta back onto all fours.
        private enum RodinPosture {
            case standing, sitting, drinking, asleep, bellyUp

            var exits: [RodinClip] {
                switch self {
                case .standing: []
                case .sitting: [.sitOut]
                case .drinking: [.drinkOut]
                case .asleep: [.restOut]
                case .bellyUp: [.bellyOut, .restOut]
                }
            }
        }
        private var rodinSkeleton: SCNNode?
        private var rodinClips: [RodinClip: SCNAnimation] = [:]
        private var rodinClipCount = 0
        private var rodinIsLow = false
        private var rodinPosture = RodinPosture.standing
        private var rodinExits: [(clip: RodinClip, at: Date)] = []
        private var rodinStandsAt = Date.distantPast
        private var rodinBusyUntil = Date.distantPast
        private var rodinNextExtra: PetExtra?
        private var rodinLastExtra: PetExtra?
        private var head: SCNNode?
        private var tail: SCNNode?
        private var tongue: SCNNode?
        private var waterBowl: SCNNode?
        private var waterRipple: SCNNode?
        private var legs: [SCNNode] = []
        private var legStandingPositions: [SCNVector3] = []
        private var openEyes: [SCNNode] = []
        private var closedEyes: [SCNNode] = []
        private var rigged = false
        private var rigKnees: [SCNNode] = []
        private var rigJaw: SCNNode?

        func load(into view: SCNView, modelURL: URL?, builtInModel: BuiltInPetModel) {
            loadedModelURL = modelURL
            loadedBuiltInModel = builtInModel
            lastBehavior = nil
            isRodinModel = false
            rodinScale = 1
            rodinSkeleton = nil
            rodinClips = [:]
            rodinIsLow = false
            rodinPosture = .standing
            rodinExits = []
            rodinStandsAt = .distantPast
            rodinBusyUntil = .distantPast
            rodinNextExtra = nil
            rodinLastExtra = nil
            head = nil
            tail = nil
            tongue = nil
            waterBowl = nil
            waterRipple = nil
            legs = []
            legStandingPositions = []
            openEyes = []
            closedEyes = []
            rigged = false
            rigKnees = []
            rigJaw = nil
            let scene = SCNScene()
            scene.background.contents = NSColor.clear
            actor = SCNNode()
            actor.name = "pet"
            scene.rootNode.addChildNode(actor)
            if let modelURL, let model = try? SCNScene(url: modelURL, options: nil) {
                for child in model.rootNode.childNodes { actor.addChildNode(child.clone()) }
                actor.scale = SCNVector3(0.8, 0.8, 0.8)
            } else if modelURL == nil, builtInModel == .rodin,
                      let bundledURL = Bundle.main.url(forResource: "Delta-Rodin-rigged-walk", withExtension: "usdz"),
                      let model = try? SCNScene(url: bundledURL, options: nil) {
                let wrapper = SCNNode()
                wrapper.name = "rodin_coordinate_conversion"
                wrapper.eulerAngles.x = -.pi / 2
                for child in model.rootNode.childNodes { wrapper.addChildNode(child.clone()) }
                actor.addChildNode(wrapper)
                let (minimum, maximum) = model.rootNode.boundingBox
                rodinScale = 1.3 / max(0.01, maximum.z - minimum.z)
                actor.scale = SCNVector3(rodinScale, rodinScale, rodinScale)
                isRodinModel = true
                bindRodinClips(in: wrapper)
            } else if let bundledURL = Bundle.main.url(forResource: "Delta", withExtension: "usdz"),
                      let model = try? SCNScene(url: bundledURL, options: nil) {
                let wrapper = SCNNode()
                wrapper.name = "delta_coordinate_conversion"
                wrapper.eulerAngles.x = -.pi / 2
                for child in model.rootNode.childNodes { wrapper.addChildNode(child.clone()) }
                actor.addChildNode(wrapper)
                actor.scale = SCNVector3(0.83, 0.83, 0.83)
                configureFurMaterials(in: wrapper)
                bindDeltaRig()
            } else {
                buildDemoDog(in: actor)
            }
            buildWaterBowl(in: scene.rootNode)
            if isRodinModel {
                // Under the muzzle in the baked drink pose, clear of the front paws.
                waterBowl?.position = SCNVector3(-0.06, 0, 0.855)
                waterBowl?.scale = SCNVector3(0.7, 0.7, 0.7)
            }
            let cameraNode = SCNNode()
            cameraNode.camera = SCNCamera()
            cameraNode.camera?.fieldOfView = 38
            cameraNode.position = isRodinModel
                ? SCNVector3(-1.65, 1.50, 3.35)
                : SCNVector3(2.15, 1.65, 4.15)
            cameraNode.look(at: SCNVector3(0, 0.52, 0))
            scene.rootNode.addChildNode(cameraNode)
            let ambient = SCNNode()
            ambient.light = SCNLight()
            ambient.light?.type = .ambient
            ambient.light?.intensity = isRodinModel ? 250 : 400
            scene.rootNode.addChildNode(ambient)
            let key = SCNNode()
            key.light = SCNLight()
            key.light?.type = .omni
            key.light?.intensity = isRodinModel ? 400 : 620
            key.position = SCNVector3(-3, 5, 5)
            scene.rootNode.addChildNode(key)
            view.scene = scene
            view.pointOfView = cameraNode
        }

        func animate(_ requested: PetBehavior) {
            // "Active" only says Delta is moving. It borrows the walk clip; the label stays general.
            let behavior: PetBehavior = requested == .active ? .walk : requested
            guard behavior != lastBehavior else { return }
            lastBehavior = behavior
            if rigged {
                animateDelta(behavior)
                return
            }
            if isRodinModel {
                animateRodin(behavior)
                return
            }
            actor.removeAllActions()
            head?.removeAllActions()
            tail?.removeAllActions()
            tongue?.removeAllActions()
            waterBowl?.removeAllActions()
            waterRipple?.removeAllActions()
            for leg in legs { leg.removeAllActions() }
            for eye in openEyes + closedEyes { eye.removeAllActions() }
            SCNTransaction.begin()
            SCNTransaction.animationDuration = behavior == .rest || behavior == .drink ? 0 : 0.3
            actor.position = SCNVector3(0, 0, 0)
            actor.eulerAngles = SCNVector3(0, 0, 0)
            head?.position = SCNVector3(0, 1.08, 0.69)
            head?.eulerAngles.x = 0
            tail?.eulerAngles = SCNVector3(-0.85, 0, 0)
            tongue?.position = SCNVector3(0, -0.13, 0.80)
            tongue?.opacity = 0
            waterBowl?.opacity = 0
            waterRipple?.opacity = 0
            waterRipple?.scale = SCNVector3(0.45, 0.45, 0.45)
            for (index, leg) in legs.enumerated() {
                leg.position = legStandingPositions[index]
                leg.eulerAngles.x = 0
            }
            for eye in openEyes { eye.opacity = 1 }
            for eye in closedEyes { eye.opacity = 0 }
            SCNTransaction.commit()

            let tailWag = SCNAction.sequence([.rotateBy(x: 0, y: 0.28, z: 0, duration: 0.24),
                                              .rotateBy(x: 0, y: -0.56, z: 0, duration: 0.48),
                                              .rotateBy(x: 0, y: 0.28, z: 0, duration: 0.24)])
            switch behavior {
            case .walk, .active:
                actor.runAction(.repeatForever(.sequence([.moveBy(x: 0, y: 0.07, z: 0, duration: 0.22),
                                                           .moveBy(x: 0, y: -0.07, z: 0, duration: 0.22)])))
                for (index, leg) in legs.enumerated() {
                    let sign: CGFloat = index.isMultiple(of: 2) ? 1 : -1
                    leg.runAction(.repeatForever(.sequence([.rotateBy(x: 0.32 * sign, y: 0, z: 0, duration: 0.22),
                                                            .rotateBy(x: -0.64 * sign, y: 0, z: 0, duration: 0.44),
                                                            .rotateBy(x: 0.32 * sign, y: 0, z: 0, duration: 0.22)])))
                }
                tail?.runAction(.repeatForever(tailWag))
            case .drink:
                let approachDuration = 1.2
                let lowerDuration = 0.55
                waterBowl?.runAction(.fadeIn(duration: 0.28), forKey: "showBowl")
                actor.runAction(.group([
                    .move(to: SCNVector3(0.54, 0, 0.08), duration: approachDuration),
                    .rotateTo(x: 0, y: 0.28, z: 0, duration: approachDuration)
                ]), forKey: "approachBowl")
                for (index, leg) in legs.enumerated() {
                    let sign: CGFloat = index.isMultiple(of: 2) ? 1 : -1
                    let step = SCNAction.sequence([
                        .rotateBy(x: 0.29 * sign, y: 0, z: 0, duration: 0.15),
                        .rotateBy(x: -0.58 * sign, y: 0, z: 0, duration: 0.30),
                        .rotateBy(x: 0.29 * sign, y: 0, z: 0, duration: 0.15)
                    ])
                    leg.runAction(.sequence([.repeat(step, count: 2),
                                             .rotateTo(x: 0, y: 0, z: 0, duration: 0.12)]),
                                  forKey: "walkToBowl")
                }
                tail?.runAction(.repeat(tailWag, count: 1), forKey: "approachTail")
                let sip = SCNAction.repeatForever(.sequence([
                    .rotateTo(x: 0.43, y: 0, z: 0, duration: 0.18),
                    .rotateTo(x: 0.38, y: 0, z: 0, duration: 0.18)
                ]))
                head?.runAction(.sequence([
                    .wait(duration: approachDuration),
                    .group([
                        .move(to: SCNVector3(0, 0.70, 0.78), duration: lowerDuration),
                        .rotateTo(x: 0.40, y: 0, z: 0, duration: lowerDuration)
                    ]),
                    sip
                ]), forKey: "sipWater")
                let lick = SCNAction.repeatForever(.sequence([
                    .moveBy(x: 0, y: -0.07, z: 0, duration: 0.18),
                    .moveBy(x: 0, y: 0.07, z: 0, duration: 0.18)
                ]))
                tongue?.runAction(.sequence([
                    .wait(duration: approachDuration + lowerDuration),
                    .fadeIn(duration: 0.12),
                    lick
                ]), forKey: "lickWater")
                let ripple = SCNAction.repeatForever(.sequence([
                    .group([.fadeIn(duration: 0.10), .scale(to: 1, duration: 0.42)]),
                    .fadeOut(duration: 0.30),
                    .scale(to: 0.45, duration: 0)
                ]))
                waterRipple?.runAction(.sequence([
                    .wait(duration: approachDuration + lowerDuration), ripple
                ]), forKey: "waterRipples")
            case .bark:
                let target = head ?? actor
                target.runAction(.repeatForever(.sequence([.rotateTo(x: 0.18, y: 0, z: 0, duration: 0.13),
                                                            .rotateTo(x: 0, y: 0, z: 0, duration: 0.18),
                                                            .wait(duration: 0.35)])))
            case .rest:
                let turnDuration = 1.35
                let lieDuration = 0.65
                let turn = SCNAction.rotateBy(x: 0, y: 2 * .pi, z: 0, duration: turnDuration)
                turn.timingMode = .easeInEaseOut
                let lieDown = SCNAction.group([
                    .move(to: SCNVector3(0, -0.35, 0.1), duration: lieDuration),
                    .rotateTo(x: 0.08, y: 0.32, z: 0, duration: lieDuration)
                ])
                lieDown.timingMode = .easeInEaseOut
                let breathe = SCNAction.repeatForever(.sequence([
                    .moveBy(x: 0, y: 0.015, z: 0, duration: 1.4),
                    .moveBy(x: 0, y: -0.015, z: 0, duration: 1.4)
                ]))
                actor.runAction(.sequence([turn, lieDown, breathe]), forKey: "lieDown")
                head?.runAction(.sequence([
                    .wait(duration: turnDuration),
                    .group([
                        .move(to: SCNVector3(0, 0.72, 0.80), duration: lieDuration),
                        .rotateTo(x: 0.25, y: 0, z: 0, duration: lieDuration)
                    ])
                ]), forKey: "restHead")
                for (index, leg) in legs.enumerated() {
                    let start = legStandingPositions[index]
                    let target = SCNVector3(start.x, 0.46, start.z + (start.z > 0 ? 0.26 : -0.08))
                    leg.runAction(.sequence([
                        .wait(duration: turnDuration),
                        .group([
                            .move(to: target, duration: lieDuration),
                            .rotateTo(x: start.z > 0 ? -1.05 : 1.15, y: 0, z: 0,
                                      duration: lieDuration)
                        ])
                    ]), forKey: "foldLeg")
                }
                for eye in openEyes {
                    eye.runAction(.sequence([.wait(duration: turnDuration + 0.38),
                                              .fadeOut(duration: 0.22)]), forKey: "closeEye")
                }
                for eye in closedEyes {
                    eye.runAction(.sequence([.wait(duration: turnDuration + 0.38),
                                              .fadeIn(duration: 0.22)]), forKey: "showClosedEye")
                }
            case .idle:
                tail?.runAction(.repeatForever(tailWag))
            case .unknown: break
            }
        }

        /// SceneKit autoplays the USDZ's baked walk. Take it off the skeleton, hold the
        /// standing pose, and load the other clips, which share the same skeleton.
        private func bindRodinClips(in root: SCNNode) {
            root.enumerateHierarchy { node, _ in
                for key in node.animationKeys {
                    if rodinSkeleton == nil, let player = node.animationPlayer(forKey: key) {
                        rodinSkeleton = node
                        rodinClips[.walk] = player.animation
                    }
                    node.removeAnimation(forKey: key)
                }
            }
            resetToBindPose(in: root)
            for clip in RodinClip.allCases where clip != .walk {
                guard let url = Bundle.main.url(forResource: "Delta-clip-\(clip.rawValue)", withExtension: "usdz"),
                      let scene = try? SCNScene(url: url, options: nil) else { continue }
                scene.rootNode.enumerateHierarchy { node, stop in
                    guard let key = node.animationKeys.first,
                          let player = node.animationPlayer(forKey: key) else { return }
                    rodinClips[clip] = player.animation
                    stop.pointee = true
                }
            }
            for (clip, animation) in rodinClips {
                animation.repeatCount = clip.loops ? .greatestFiniteMagnitude : 1
                animation.isRemovedOnCompletion = false
                animation.fillsForward = true
            }
        }

        /// Fades a clip in on top of the current one, which is dropped once it is covered.
        /// Fading both at once would let the standing pose show through in between.
        private func playRodin(_ clip: RodinClip, fade: TimeInterval) {
            guard let skeleton = rodinSkeleton, let animation = rodinClips[clip] else { return }
            animation.blendInDuration = fade
            let covered = skeleton.animationKeys
            rodinClipCount += 1
            let player = SCNAnimationPlayer(animation: animation)
            skeleton.addAnimationPlayer(player, forKey: "\(clip.rawValue)-\(rodinClipCount)")
            player.play()
            DispatchQueue.main.asyncAfter(deadline: .now() + fade + 0.1) {
                for key in covered { skeleton.removeAnimation(forKey: key) }
            }
        }

        /// Runs on the main queue after a delay, unless the pet changes state first.
        private func afterRodin(_ delay: TimeInterval, _ body: @escaping () -> Void) {
            let current = lastBehavior
            let skeleton = rodinSkeleton
            actor.runAction(.sequence([.wait(duration: delay), .run { [weak self] _ in
                DispatchQueue.main.async {
                    guard let self, self.lastBehavior == current,
                          self.rodinSkeleton === skeleton else { return }
                    body()
                }
            }]))
        }

        /// The USDZ's rest pose is a walk frame, so stand the bones back in the pose
        /// the mesh was bound in.
        private func resetToBindPose(in root: SCNNode) {
            guard let skinner = root.childNodes(passingTest: { node, _ in node.skinner != nil }).first?.skinner,
                  let inverseBinds = skinner.boneInverseBindTransforms?.map(\.scnMatrix4Value)
            else { return }
            let bones = skinner.bones
            for (index, bone) in bones.enumerated() {
                let bind = SCNMatrix4Invert(inverseBinds[index])
                if let parent = bones.firstIndex(where: { $0 === bone.parent }) {
                    bone.transform = SCNMatrix4Mult(bind, inverseBinds[parent])
                } else {
                    bone.transform = bind
                }
            }
        }

        /// Cancels pending clips and puts the props away.
        private func clearRodinStage() {
            actor.removeAllActions()
            waterBowl?.removeAllActions()
            waterRipple?.removeAllActions()
            waterRipple?.opacity = 0
            waterRipple?.scale = SCNVector3(0.45, 0.45, 0.45)
            // Let the head leave the bowl before it goes.
            waterBowl?.runAction(.sequence([.wait(duration: 0.35), .fadeOut(duration: 0.5)]), forKey: "bowl")
        }

        private func rodinDuration(_ clip: RodinClip) -> TimeInterval {
            rodinClips[clip]?.duration ?? 0
        }

        private func animateRodin(_ behavior: PetBehavior) {
            clearRodinStage()
            // Leaving a half-finished lie-down or the bowl needs longer than a gait change.
            let fade = rodinIsLow ? 0.7 : 0.3
            rodinIsLow = false

            if behavior != .idle {
                rodinNextExtra = nil
            } else if rodinNextExtra == nil, rodinPosture == .asleep || rodinPosture == .bellyUp {
                rodinNextExtra = .stretch   // the first thing after a nap
            }
            if rodinPosture != .standing {
                // Get back onto all fours before doing anything else.
                var start = max(Date(), rodinBusyUntil)
                rodinExits = []
                for clip in rodinPosture.exits {
                    rodinExits.append((clip: clip, at: start))
                    start.addTimeInterval(max(0, rodinDuration(clip) - 0.1))
                }
                rodinStandsAt = start
                rodinPosture = .standing
            }
            rodinBusyUntil = .distantPast
            // Exits still to come survive another change of state on the way up.
            for exit in rodinExits {
                let begin: () -> Void = { [weak self] in
                    guard let self else { return }
                    self.rodinExits.removeAll { $0.at == exit.at }
                    self.playRodin(exit.clip, fade: 0.3)
                }
                let wait = exit.at.timeIntervalSinceNow
                if wait > 0 { afterRodin(wait, begin) } else { begin() }
            }
            let rising = rodinStandsAt.timeIntervalSinceNow
            if rising > 0 {
                afterRodin(rising) { [weak self] in self?.startRodin(behavior, fade: 0.3) }
            } else {
                startRodin(behavior, fade: fade)
            }
        }

        private func startRodin(_ behavior: PetBehavior, fade: TimeInterval) {
            switch behavior {
            case .idle:
                if let extra = rodinNextExtra {
                    rodinNextExtra = nil
                    passTime(extra, fade: fade)
                } else {
                    idleRodin(fade: fade)
                }
            case .walk, .active:
                playRodin(.walk, fade: fade)
            case .rest:
                rodinIsLow = true
                guard let clip = RodinClip.bedtime.randomElement() else { return }
                playRodin(clip, fade: fade)
                // The bedtime clip ends in the first frame of the sleeping loop.
                afterRodin(rodinDuration(clip)) { [weak self] in
                    self?.sleepRodin(fade: 0)
                }
            case .drink:
                rodinIsLow = true
                waterBowl?.runAction(.fadeIn(duration: 0.25), forKey: "bowl")
                playRodin(.drinkIn, fade: fade)
                afterRodin(1.0) { [weak self] in
                    self?.rodinIsLow = false
                    self?.rodinPosture = .drinking
                    self?.playRodin(.drink, fade: 0.2)
                }
                waterRipple?.runAction(.sequence([
                    .wait(duration: 1.1),
                    .repeatForever(.sequence([
                        .group([.fadeIn(duration: 0.10), .scale(to: 1, duration: 0.42)]),
                        .fadeOut(duration: 0.30),
                        .scale(to: 0.45, duration: 0)
                    ]))
                ]), forKey: "ripple")
            case .bark:
                playRodin(.bark, fade: fade)
            case .unknown:
                // No claim about what Delta is doing: settle into a still standing pose.
                for key in rodinSkeleton?.animationKeys ?? [] {
                    rodinSkeleton?.removeAnimation(forKey: key, blendOutDuration: fade)
                }
            }
        }

        /// Stands about, and every so often finds something to do.
        private func idleRodin(fade: TimeInterval) {
            playRodin(.idle, fade: fade)
            let choices: [PetExtra] = [.sit, .sit, .tilt, .tilt, .shake, .stretch]
            guard let next = choices.filter({ $0 != rodinLastExtra }).randomElement() else { return }
            afterRodin(TimeInterval.random(in: 20.0...45.0)) { [weak self] in
                self?.passTime(next, fade: 0.3)
            }
        }

        private func passTime(_ extra: PetExtra, fade: TimeInterval) {
            let clip: RodinClip
            switch extra {
            case .sit: sitRodin(fade: fade); return
            case .stretch: clip = .stretch
            case .shake: clip = .shake
            case .tilt: clip = .tilt
            case .bellyUp: return
            }
            rodinLastExtra = extra
            rodinIsLow = true
            playRodin(clip, fade: fade)
            afterRodin(rodinDuration(clip)) { [weak self] in
                self?.rodinIsLow = false
                self?.idleRodin(fade: 0.3)
            }
        }

        private func sitRodin(fade: TimeInterval) {
            let down = rodinDuration(.sitIn)
            let up = down + TimeInterval.random(in: 20.0...45.0)
            rodinLastExtra = .sit
            rodinIsLow = true
            playRodin(.sitIn, fade: fade)
            afterRodin(down) { [weak self] in
                self?.rodinIsLow = false
                self?.rodinPosture = .sitting
                self?.playRodin(.sit, fade: 0.3)
            }
            afterRodin(up) { [weak self] in
                self?.rodinIsLow = true
                self?.rodinPosture = .standing
                self?.playRodin(.sitOut, fade: 0.3)
            }
            afterRodin(up + rodinDuration(.sitOut)) { [weak self] in
                self?.rodinIsLow = false
                self?.idleRodin(fade: 0.3)
            }
        }

        /// Sleeps on the paws, and now and then rolls belly up after at least half an hour.
        private func sleepRodin(fade: TimeInterval) {
            rodinIsLow = false
            rodinPosture = .asleep
            playRodin(.rest, fade: fade)
            let minute: TimeInterval = 60
            let wait = TimeInterval.random(in: (30 * minute)...(45 * minute))
            let stay = TimeInterval.random(in: (3 * minute)...(8 * minute))
            afterRodin(wait) { [weak self] in self?.rollRodinOver(stay: stay) }
        }

        private func rollRodinOver(stay: TimeInterval) {
            let over = rodinDuration(.bellyIn)
            let back = rodinDuration(.bellyOut)
            rodinPosture = .bellyUp
            playRodin(.bellyIn, fade: 0.4)
            afterRodin(over) { [weak self] in self?.playRodin(.belly, fade: 0) }
            afterRodin(over + stay) { [weak self] in
                self?.rodinPosture = .asleep
                self?.rodinBusyUntil = Date().addingTimeInterval(back)
                self?.playRodin(.bellyOut, fade: 0.4)
            }
            afterRodin(over + stay + back) { [weak self] in self?.sleepRodin(fade: 0.2) }
        }

        /// Control panel test: shows an occasional motion now instead of waiting for it.
        func show(_ extra: PetExtra) {
            guard isRodinModel else { return }
            if extra != .bellyUp {
                rodinNextExtra = extra
                lastBehavior = .idle
                animateRodin(.idle)
                return
            }
            guard rodinPosture != .bellyUp else { return }
            // Skip the bedtime routine and the half-hour wait.
            clearRodinStage()
            let wasAsleep = rodinPosture == .asleep
            lastBehavior = .rest
            rodinIsLow = false
            rodinPosture = .asleep
            rodinExits = []
            rodinStandsAt = .distantPast
            rodinNextExtra = nil
            if !wasAsleep { playRodin(.rest, fade: 0.6) }
            afterRodin(wasAsleep ? 0 : 0.9) { [weak self] in self?.rollRodinOver(stay: 15) }
        }

        /// Hair cards ("fur_*" meshes/materials) are alpha-cut sheets: draw both sides,
        /// discard transparent texels and keep depth writes so thousands of cards sort correctly.
        private func configureFurMaterials(in root: SCNNode) {
            root.enumerateHierarchy { node, _ in
                guard let geometry = node.geometry else { return }
                let nodeIsFur = (node.name ?? "").hasPrefix("fur_")
                for material in geometry.materials
                where nodeIsFur || (material.name ?? "").hasPrefix("fur_") {
                    material.isDoubleSided = true
                    if material.transparent.contents == nil {
                        material.transparent.contents = material.diffuse.contents
                    }
                    material.transparencyMode = .aOne
                    material.blendMode = .replace
                    material.writesToDepthBuffer = true
                    material.readsFromDepthBuffer = true
                    material.shaderModifiers = [.fragment: """
                        if (_output.color.a < 0.5) { discard_fragment(); }
                        _output.color.a = 1.0;
                        """]
                }
            }
        }

        private func bindDeltaRig() {
            func named(_ name: String) -> SCNNode? {
                actor.childNode(withName: name, recursively: true)
            }
            head = named("delta_head")
            tail = named("delta_tail")
            tongue = named("delta_tongue")
            rigJaw = named("delta_jaw")
            let tags = ["fl", "fr", "hl", "hr"]
            legs = tags.compactMap { named("delta_leg_\($0)") }
            rigKnees = tags.compactMap { named("delta_knee_\($0)") }
            legStandingPositions = legs.map(\.position)
            openEyes = ["left", "right"].compactMap { named("delta_eye_\($0)") }
            closedEyes = ["left", "right"].compactMap { named("delta_closed_eye_\($0)") }
            for eye in closedEyes { eye.opacity = 0 }
            tongue?.opacity = 0
            rigged = head != nil && tail != nil && legs.count == 4 && rigKnees.count == 4
        }

        private func animateDelta(_ behavior: PetBehavior) {
            let all = [actor, head, tail, tongue, rigJaw, waterBowl, waterRipple]
                .compactMap { $0 } + legs + rigKnees + openEyes + closedEyes
            for node in all { node.removeAllActions() }
            SCNTransaction.begin()
            SCNTransaction.animationDuration = 0.22
            actor.position = SCNVector3Zero
            actor.eulerAngles = SCNVector3Zero
            head?.position = SCNVector3(0, -1.06, 1.42)
            head?.eulerAngles = SCNVector3Zero
            tail?.eulerAngles = SCNVector3Zero
            rigJaw?.eulerAngles = SCNVector3Zero
            tongue?.position = SCNVector3(0, -0.35, -0.115)
            tongue?.opacity = 0
            waterBowl?.opacity = 0
            waterRipple?.opacity = 0
            waterRipple?.scale = SCNVector3(0.45, 0.45, 0.45)
            for (index, leg) in legs.enumerated() {
                leg.position = legStandingPositions[index]
                leg.eulerAngles = SCNVector3Zero
            }
            for knee in rigKnees { knee.eulerAngles = SCNVector3Zero }
            for eye in openEyes { eye.opacity = 1 }
            for eye in closedEyes { eye.opacity = 0 }
            SCNTransaction.commit()

            let wag = SCNAction.repeatForever(.sequence([
                .rotateTo(x: 0, y: 0, z: 0.30, duration: 0.28),
                .rotateTo(x: 0, y: 0, z: -0.30, duration: 0.56),
                .rotateTo(x: 0, y: 0, z: 0, duration: 0.28)
            ]))
            switch behavior {
            case .idle:
                tail?.runAction(wag, forKey: "wag")
                actor.runAction(.repeatForever(.sequence([
                    .moveBy(x: 0, y: 0.010, z: 0, duration: 1.3),
                    .moveBy(x: 0, y: -0.010, z: 0, duration: 1.3)
                ])), forKey: "breathe")
            case .walk, .active:
                startGait(cycles: nil)
                tail?.runAction(wag, forKey: "wag")
            case .rest:
                let turn = SCNAction.rotateBy(x: 0, y: 2 * .pi, z: 0, duration: 1.25)
                turn.timingMode = .easeInEaseOut
                let settle = SCNAction.group([
                    .move(to: SCNVector3(0, -0.50, 0.08), duration: 0.72),
                    .rotateTo(x: 0.10, y: 0.20, z: 0, duration: 0.72)
                ])
                settle.timingMode = .easeInEaseOut
                actor.runAction(.sequence([turn, settle, .repeatForever(.sequence([
                    .moveBy(x: 0, y: 0.012, z: 0, duration: 1.45),
                    .moveBy(x: 0, y: -0.012, z: 0, duration: 1.45)
                ]))]), forKey: "rest")
                for (index, leg) in legs.enumerated() {
                    let stance = legStandingPositions[index]
                    let target = SCNVector3(stance.x,
                                            stance.y + (index < 2 ? -0.20 : -0.08),
                                            stance.z)
                    leg.runAction(.sequence([.wait(duration: 1.25),
                        .group([.rotateTo(x: index < 2 ? -1.18 : 1.30, y: 0, z: 0,
                                          duration: 0.72),
                                .move(to: target, duration: 0.72)])]), forKey: "fold")
                }
                for (index, knee) in rigKnees.enumerated() {
                    knee.runAction(.sequence([.wait(duration: 1.25),
                        .rotateTo(x: index < 2 ? 0.40 : -1.48, y: 0, z: 0,
                                  duration: 0.72)]), forKey: "bend")
                }
                head?.runAction(.sequence([.wait(duration: 1.25),
                    .group([.move(to: SCNVector3(0, -1.10, 1.10), duration: 0.72),
                            .rotateTo(x: 0.14, y: 0, z: 0, duration: 0.72)])]),
                                forKey: "restHead")
                for eye in openEyes { eye.runAction(.sequence([
                    .wait(duration: 1.87), .fadeOut(duration: 0.25)])) }
                for eye in closedEyes { eye.runAction(.sequence([
                    .wait(duration: 1.87), .fadeIn(duration: 0.25)])) }
            case .drink:
                let approach = 1.3
                let lower = 0.65
                waterBowl?.runAction(.fadeIn(duration: 0.25), forKey: "showBowl")
                actor.runAction(.group([
                    .move(to: SCNVector3(0.45, 0, 0.03), duration: approach),
                    .rotateTo(x: 0, y: 0.20, z: 0, duration: approach)
                ]), forKey: "approach")
                startGait(cycles: 2)
                head?.runAction(.sequence([.wait(duration: approach),
                    .group([.move(to: SCNVector3(0, -1.06, 0.88), duration: lower),
                            .rotateTo(x: 0.58, y: 0, z: 0, duration: lower)]),
                    .repeatForever(.sequence([
                        .rotateTo(x: 0.61, y: 0, z: 0, duration: 0.18),
                        .rotateTo(x: 0.55, y: 0, z: 0, duration: 0.18)
                    ]))]), forKey: "lapHead")
                tongue?.runAction(.sequence([.wait(duration: approach + lower),
                    .fadeIn(duration: 0.10), .repeatForever(.sequence([
                        .moveBy(x: 0, y: -0.05, z: -0.045, duration: 0.17),
                        .moveBy(x: 0, y: 0.05, z: 0.045, duration: 0.17)
                    ]))]), forKey: "lapTongue")
                waterRipple?.runAction(.sequence([
                    .wait(duration: approach + lower),
                    .repeatForever(.sequence([
                        .group([.fadeIn(duration: 0.1), .scale(to: 1, duration: 0.4)]),
                        .fadeOut(duration: 0.28), .scale(to: 0.45, duration: 0)
                    ]))]), forKey: "ripple")
            case .bark:
                head?.runAction(.repeatForever(.sequence([
                    .rotateTo(x: -0.17, y: 0, z: 0, duration: 0.14),
                    .rotateTo(x: 0, y: 0, z: 0, duration: 0.20),
                    .wait(duration: 0.38)
                ])), forKey: "barkHead")
                rigJaw?.runAction(.repeatForever(.sequence([
                    .rotateTo(x: -0.36, y: 0, z: 0, duration: 0.12),
                    .rotateTo(x: 0, y: 0, z: 0, duration: 0.19),
                    .wait(duration: 0.41)
                ])), forKey: "barkJaw")
            case .unknown: break
            }
        }

        private func startGait(cycles: Int?) {
            let stepDuration = 0.58
            for (index, leg) in legs.enumerated() {
                let phase = (index == 0 || index == 3) ? 0.0 : stepDuration / 2
                let step = SCNAction.sequence([
                    .rotateTo(x: -0.34, y: 0, z: 0, duration: stepDuration / 4),
                    .rotateTo(x: 0.34, y: 0, z: 0, duration: stepDuration / 2),
                    .rotateTo(x: 0, y: 0, z: 0, duration: stepDuration / 4)
                ])
                let motion = cycles.map { SCNAction.repeat(step, count: $0) }
                    ?? SCNAction.repeatForever(step)
                leg.runAction(.sequence([.wait(duration: phase), motion]), forKey: "gait")
            }
            for (index, knee) in rigKnees.enumerated() {
                let phase = (index == 0 || index == 3) ? 0.0 : stepDuration / 2
                let bend = SCNAction.sequence([
                    .rotateTo(x: index < 2 ? 0.38 : -0.38, y: 0, z: 0,
                              duration: stepDuration / 3),
                    .rotateTo(x: 0, y: 0, z: 0, duration: stepDuration * 2 / 3)
                ])
                let motion = cycles.map { SCNAction.repeat(bend, count: $0) }
                    ?? SCNAction.repeatForever(bend)
                knee.runAction(.sequence([.wait(duration: phase), motion]), forKey: "gaitKnee")
            }
            if cycles == nil {
                actor.runAction(.repeatForever(.sequence([
                    .moveBy(x: 0, y: 0.045, z: 0, duration: stepDuration / 2),
                    .moveBy(x: 0, y: -0.045, z: 0, duration: stepDuration / 2)
                ])), forKey: "gaitBob")
            }
        }

        private func buildDemoDog(in root: SCNNode) {
            func part(_ geometry: SCNGeometry, color: NSColor, at position: SCNVector3,
                      scale: SCNVector3 = SCNVector3(1, 1, 1)) -> SCNNode {
                geometry.firstMaterial?.diffuse.contents = color
                geometry.firstMaterial?.lightingModel = .physicallyBased
                let node = SCNNode(geometry: geometry)
                node.position = position
                node.scale = scale
                root.addChildNode(node)
                return node
            }
            let white = NSColor(calibratedRed: 0.91, green: 0.93, blue: 0.92, alpha: 1)
            let silver = NSColor(calibratedRed: 0.57, green: 0.61, blue: 0.64, alpha: 1)
            let charcoal = NSColor(calibratedRed: 0.18, green: 0.21, blue: 0.24, alpha: 1)
            let dark = NSColor(calibratedRed: 0.09, green: 0.11, blue: 0.13, alpha: 1)
            _ = part(SCNSphere(radius: 0.7), color: silver,
                     at: SCNVector3(0, 0.8, 0), scale: SCNVector3(0.73, 0.63, 1.12))
            _ = part(SCNSphere(radius: 0.58), color: charcoal,
                     at: SCNVector3(0.08, 1.15, -0.21), scale: SCNVector3(0.76, 0.36, 1.07))
            _ = part(SCNSphere(radius: 0.50), color: white,
                     at: SCNVector3(0, 0.78, 0.56), scale: SCNVector3(0.94, 1.13, 0.65))
            for x: Float in [-0.39, 0.39] {
                _ = part(SCNSphere(radius: 0.20), color: white,
                         at: SCNVector3(x, 0.99, 0.55), scale: SCNVector3(0.65, 1.26, 0.78))
            }
            let headPivot = SCNNode()
            headPivot.position = SCNVector3(0, 1.08, 0.69)
            root.addChildNode(headPivot)
            head = headPivot
            func headPart(_ geometry: SCNGeometry, color: NSColor, at position: SCNVector3,
                          scale: SCNVector3 = SCNVector3(1, 1, 1)) {
                geometry.firstMaterial?.diffuse.contents = color
                let node = SCNNode(geometry: geometry)
                node.position = position
                node.scale = scale
                headPivot.addChildNode(node)
            }
            headPart(SCNSphere(radius: 0.43), color: silver, at: SCNVector3(0, 0.18, 0),
                     scale: SCNVector3(0.96, 0.92, 1.1))
            headPart(SCNSphere(radius: 0.27), color: charcoal,
                     at: SCNVector3(-0.22, 0.27, 0.23), scale: SCNVector3(0.78, 1.0, 0.42))
            headPart(SCNSphere(radius: 0.28), color: white,
                     at: SCNVector3(0, 0.12, 0.26), scale: SCNVector3(0.48, 1.23, 0.67))
            headPart(SCNSphere(radius: 0.27), color: white, at: SCNVector3(0, 0.02, 0.43),
                     scale: SCNVector3(0.97, 0.68, 1.45))
            headPart(SCNSphere(radius: 0.105), color: dark, at: SCNVector3(0, 0.08, 0.79))
            let tongueNode = SCNNode(geometry: SCNCapsule(capRadius: 0.047, height: 0.24))
            tongueNode.geometry?.firstMaterial?.diffuse.contents = NSColor(
                calibratedRed: 0.88, green: 0.28, blue: 0.39, alpha: 1)
            tongueNode.position = SCNVector3(0, -0.13, 0.80)
            tongueNode.opacity = 0
            headPivot.addChildNode(tongueNode)
            tongue = tongueNode
            for x: Float in [-0.19, 0.19] {
                let eyeColor = x < 0
                    ? NSColor(calibratedRed: 0.50, green: 0.70, blue: 0.78, alpha: 1)
                    : dark
                let eye = SCNNode(geometry: SCNSphere(radius: 0.062))
                eye.geometry?.firstMaterial?.diffuse.contents = eyeColor
                eye.position = SCNVector3(x, 0.29, 0.37)
                headPivot.addChildNode(eye)
                openEyes.append(eye)
                let closedEye = SCNNode(geometry: SCNCapsule(capRadius: 0.014, height: 0.14))
                closedEye.geometry?.firstMaterial?.diffuse.contents = dark
                closedEye.position = SCNVector3(x, 0.29, 0.43)
                closedEye.eulerAngles.z = .pi / 2
                closedEye.opacity = 0
                headPivot.addChildNode(closedEye)
                closedEyes.append(closedEye)
                let ear = SCNNode(geometry: SCNCone(topRadius: 0.015, bottomRadius: 0.19, height: 0.46))
                ear.geometry?.firstMaterial?.diffuse.contents = charcoal
                ear.position = SCNVector3(x * 1.65, 0.53, -0.05)
                ear.eulerAngles.z = x < 0 ? 0.2 : -0.2
                headPivot.addChildNode(ear)
            }
            for x: Float in [-0.34, 0.34] {
                for z: Float in [-0.52, 0.54] {
                    let leg = part(SCNCapsule(capRadius: 0.14, height: 0.62), color: white,
                                   at: SCNVector3(x, 0.39, z))
                    legs.append(leg)
                    legStandingPositions.append(leg.position)
                }
            }
            let tailNode = part(SCNCapsule(capRadius: 0.14, height: 0.62), color: silver,
                                at: SCNVector3(0, 1.04, -0.92))
            tailNode.eulerAngles.x = -0.85
            tail = tailNode
        }

        private func buildWaterBowl(in root: SCNNode) {
            let bowl = SCNNode()
            bowl.position = SCNVector3(0.85, 0, 1.45)
            bowl.opacity = 0
            root.addChildNode(bowl)
            waterBowl = bowl

            let base = SCNNode(geometry: SCNCylinder(radius: 0.29, height: 0.15))
            base.geometry?.firstMaterial?.diffuse.contents = NSColor(
                calibratedRed: 0.22, green: 0.49, blue: 0.72, alpha: 1)
            base.position.y = 0.08
            bowl.addChildNode(base)

            let water = SCNNode(geometry: SCNCylinder(radius: 0.235, height: 0.012))
            water.geometry?.firstMaterial?.diffuse.contents = NSColor(
                calibratedRed: 0.57, green: 0.84, blue: 0.95, alpha: 1)
            water.geometry?.firstMaterial?.specular.contents = NSColor.white
            water.position.y = 0.158
            bowl.addChildNode(water)

            let rim = SCNNode(geometry: SCNTorus(ringRadius: 0.27, pipeRadius: 0.045))
            rim.geometry?.firstMaterial?.diffuse.contents = NSColor(
                calibratedRed: 0.30, green: 0.63, blue: 0.84, alpha: 1)
            rim.position.y = 0.17
            bowl.addChildNode(rim)

            let ripple = SCNNode(geometry: SCNTorus(ringRadius: 0.10, pipeRadius: 0.009))
            ripple.geometry?.firstMaterial?.diffuse.contents = NSColor.white
            ripple.position.y = 0.178
            ripple.opacity = 0
            ripple.scale = SCNVector3(0.45, 0.45, 0.45)
            bowl.addChildNode(ripple)
            waterRipple = ripple
        }
    }
}
