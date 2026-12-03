import ModelIO
import SceneKit
import SceneKit.ModelIO
import simd
import SwiftUI

// MARK: - Orientation math

/// How the IMU sits inside the housing. Not measured yet, so the user picks it.
/// 0–3: chip facing the top (+Y) face, turned 0/90/180/270° about the thin axis.
/// 4–7: chip facing the bottom (−Y) face, same turns.
struct Mount: Hashable, Identifiable {
    let raw: Int
    var id: Int { raw }
    var faceDown: Bool { raw >= 4 }
    var turns: Int { raw % 4 }
    static let all = (0..<8).map(Mount.init)
    /// Default: chip up, turned 180°. Checked on the real band (2026-12-02): with
    /// 0° both pitch and roll moved the wrong way, which is what a 180° turn fixes.
    static let defaultRaw = 2

    var label: String { "\(faceDown ? "Chip down" : "Chip up") · \(turns * 90)°" }

    /// IMU body frame → model frame. The IMU's z (up when flat) goes to the model's ±Y.
    var rotation: simd_quatd {
        simd_quatd(angle: Double(turns) * .pi / 2, axis: [0, 1, 0])
            * simd_quatd(angle: faceDown ? .pi / 2 : -.pi / 2, axis: [1, 0, 0])
    }
}

enum Attitude {
    private static func deg(_ d: Double) -> Double { d * .pi / 180 }

    /// Board attitude from the firmware's angles (aerospace Z-Y-X: yaw, then pitch, then roll).
    static func board(yaw: Double, pitch: Double, roll: Double) -> simd_quatd {
        simd_quatd(angle: deg(yaw), axis: [0, 0, 1])
            * simd_quatd(angle: deg(pitch), axis: [0, 1, 0])
            * simd_quatd(angle: deg(roll), axis: [1, 0, 0])
    }

    /// How the housing looks on screen at neutral: top face toward the viewer
    /// (seen a little from above and to the side), turned 90° clockwise so the
    /// strap runs left–right like a forearm held up to check the time.
    static let rest: simd_quatd =
        simd_quatd(angle: deg(-32), axis: [1, 0, 0])
        * simd_quatd(angle: deg(-16), axis: [0, 1, 0])
        * simd_quatd(angle: deg(-90), axis: [0, 0, 1])
        * simd_quatd(angle: deg(90), axis: [1, 0, 0])

    /// Model orientation for SceneKit:  rest · B · R0⁻¹ · R · B⁻¹
    ///
    /// R is the board's attitude, R0 the neutral pose (pitch/roll only; yaw is
    /// zeroed on the board itself), B the mount. So at neutral the model sits at
    /// `rest`, and any tilt from neutral turns it about the matching model axis.
    static func display(yaw: Double, pitch: Double, roll: Double,
                        mount: Mount, neutral: (pitch: Double, roll: Double)?) -> simd_quatf {
        let r = board(yaw: yaw, pitch: pitch, roll: roll)
        let r0 = neutral.map { board(yaw: 0, pitch: $0.pitch, roll: $0.roll) }
            ?? simd_quatd(ix: 0, iy: 0, iz: 0, r: 1)
        let b = mount.rotation
        let q = (rest * b * r0.inverse * r * b.inverse).normalized
        return simd_quatf(ix: Float(q.imag.x), iy: Float(q.imag.y), iz: Float(q.imag.z), r: Float(q.real))
    }
}

// MARK: - Scene

/// The housing mesh (Resources/housing.obj, millimetres) with soft lights on a clear background.
final class HousingScene {
    let scene = SCNScene()
    let pivot = SCNNode()

    /// Loaded once and shared by every view.
    private static let geometry: SCNGeometry? = {
        guard let url = Bundle.main.url(forResource: "housing", withExtension: "obj") else { return nil }
        let asset = MDLAsset(url: url)
        guard let mesh = asset.childObjects(of: MDLMesh.self).first as? MDLMesh else { return nil }
        // The OBJ has no normals; smooth them, keeping edges sharper than ~50°.
        mesh.addNormals(withAttributeNamed: MDLVertexAttributeNormal, creaseThreshold: 0.65)
        let geometry = SCNGeometry(mdlMesh: mesh)
        let m = SCNMaterial()
        m.lightingModel = .blinn
        m.diffuse.contents = PlatformColor(red: 1, green: 0.58, blue: 0.0, alpha: 1)
        m.specular.contents = PlatformColor(white: 1, alpha: 0.35)
        m.shininess = 0.35
        m.isDoubleSided = true
        geometry.materials = [m]
        return geometry
    }()

    init() {
        scene.background.contents = PlatformColor.clear
        scene.rootNode.addChildNode(pivot)

        if let g = Self.geometry {
            pivot.addChildNode(SCNNode(geometry: g))
        } else {
            // Fallback block of the same size if the mesh is missing.
            let box = SCNBox(width: 41, height: 13.7, length: 46.1, chamferRadius: 5)
            box.firstMaterial?.diffuse.contents = PlatformColor.orange
            pivot.addChildNode(SCNNode(geometry: box))
        }
        // Short strap stubs at the ±Z ends so it reads as a band.
        for side in [-1.0, 1.0] {
            let strap = SCNBox(width: 24, height: 2.6, length: 22, chamferRadius: 1.2)
            strap.firstMaterial?.diffuse.contents = PlatformColor(white: 0.16, alpha: 1)
            strap.firstMaterial?.lightingModel = .blinn
            let node = SCNNode(geometry: strap)
            node.simdPosition = [0, -3.5, Float(side * 31)]
            node.simdEulerAngles.x = Float(side * 0.22)
            node.opacity = 0.9
            pivot.addChildNode(node)
        }

        let camera = SCNCamera()
        camera.fieldOfView = 28
        camera.zNear = 1
        camera.zFar = 1000
        let cameraNode = SCNNode()
        cameraNode.camera = camera
        cameraNode.simdPosition = [0, 0, 175]
        scene.rootNode.addChildNode(cameraNode)

        func light(_ type: SCNLight.LightType, _ intensity: CGFloat, at position: SIMD3<Float>? = nil) {
            let l = SCNLight()
            l.type = type
            l.intensity = intensity
            let n = SCNNode()
            n.light = l
            if let position {
                n.simdPosition = position
                n.simdLook(at: [0, 0, 0])
            }
            scene.rootNode.addChildNode(n)
        }
        light(.ambient, 380)
        light(.directional, 750, at: [-60, 90, 120])   // key, upper left
        light(.directional, 260, at: [90, -30, 80])    // fill, lower right
    }
}

#if os(iOS)
typealias PlatformColor = UIColor

struct HousingSceneView: UIViewRepresentable {
    var orientation: simd_quatf

    func makeCoordinator() -> HousingScene { HousingScene() }

    func makeUIView(context: Context) -> SCNView {
        let view = SCNView()
        view.scene = context.coordinator.scene
        view.backgroundColor = .clear
        view.antialiasingMode = .multisampling4X
        view.isUserInteractionEnabled = false
        return view
    }

    func updateUIView(_ view: SCNView, context: Context) {
        context.coordinator.pivot.simdOrientation = orientation
    }
}
#else
typealias PlatformColor = NSColor

struct HousingSceneView: NSViewRepresentable {
    var orientation: simd_quatf

    func makeCoordinator() -> HousingScene { HousingScene() }

    func makeNSView(context: Context) -> SCNView {
        let view = SCNView()
        view.scene = context.coordinator.scene
        view.backgroundColor = .clear
        view.antialiasingMode = .multisampling4X
        return view
    }

    func updateNSView(_ view: SCNView, context: Context) {
        context.coordinator.pivot.simdOrientation = orientation
    }
}
#endif

/// The housing turned by the latest sample, using the saved mount and neutral pose.
struct HousingView: View {
    let sample: Sample
    @AppStorage(Key.mount) private var mount = Mount.defaultRaw
    @AppStorage(Key.hasNeutral) private var hasNeutral = false
    @AppStorage(Key.neutralPitch) private var neutralPitch = 0.0
    @AppStorage(Key.neutralRoll) private var neutralRoll = 0.0

    var body: some View {
        HousingSceneView(orientation: Attitude.display(
            yaw: sample.yaw, pitch: sample.pitch, roll: sample.roll,
            mount: Mount(raw: mount),
            neutral: hasNeutral ? (neutralPitch, neutralRoll) : nil))
        .accessibilityLabel("3D band, yaw \(Int(sample.yaw))°, pitch \(Int(sample.pitch))°, roll \(Int(sample.roll))°")
    }
}
