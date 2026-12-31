import SwiftUI

extension Color {
    static func pair(_ light: UInt32, _ dark: UInt32) -> Color {
        Color(nsColor: NSColor(name: nil) { a in
            let v = a.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
            return NSColor(srgbRed: CGFloat(v >> 16 & 255) / 255, green: CGFloat(v >> 8 & 255) / 255, blue: CGFloat(v & 255) / 255, alpha: 1)
        })
    }
    static let you = pair(0xE0532B, 0xFF8159)       // your voice
    static let other = pair(0x0B7F78, 0x45CFC2)     // the AI's voice
    static let page = pair(0xFBFAF8, 0x15181A)
    static let raised = pair(0xFFFFFF, 0x1F2426)
}

/// Two strands, one per voice, that swell with what the app really hears and says.
/// Drawn with Core Animation: SwiftUI's own canvas cost over ten times the processor time for the same picture.
struct Ribbon: NSViewRepresentable {
    let meter: Meter
    let on: Bool
    var rest = 0.1                                // how far the strands part when nobody is talking
    @Environment(\.accessibilityReduceMotion) private var still

    func makeNSView(context: Context) -> Strands { Strands(meter) }
    func updateNSView(_ v: Strands, context: Context) { v.on = on; v.rest = rest; v.still = still; v.wake() }
}

final class Strands: NSView {
    var on = false, rest = 0.1, still = false
    private let meter: Meter
    private var link: CADisplayLink?
    private var me = 0.0, ai = 0.0, phase = 0.0, last = 0.0
    private let groups: [(layer: CALayer, threads: [CAShapeLayer], color: NSColor, shift: Double)]
    private let fade = CAGradientLayer()

    init(_ m: Meter) {
        meter = m
        groups = [(Color.other, 0.0), (Color.you, Double.pi)].map { color, shift in
            let g = CALayer(), threads = (0..<4).map { k in
                let t = CAShapeLayer()
                t.fillColor = nil; t.lineWidth = k == 0 ? 2.6 : 1.4; t.lineCap = .round; t.lineJoin = .round
                t.opacity = k == 0 ? 1 : 0.42 - 0.1 * Float(k)
                g.addSublayer(t)
                return t
            }
            return (g, threads, NSColor(color), shift)
        }
        super.init(frame: .zero)
        wantsLayer = true
        fade.colors = [CGColor.clear, CGColor.black, CGColor.black, CGColor.clear]
        fade.locations = [0, 0.35, 0.65, 1]
        fade.startPoint = .zero; fade.endPoint = CGPoint(x: 1, y: 0)
        groups.forEach { layer!.addSublayer($0.layer) }
        layer!.mask = fade
        setAccessibilityElement(false)
    }
    required init?(coder: NSCoder) { fatalError() }

    override func viewDidMoveToWindow() {
        link?.invalidate(); link = nil
        guard window != nil else { return }
        link = displayLink(target: self, selector: #selector(tick))
        link?.preferredFrameRateRange = CAFrameRateRange(minimum: 20, maximum: 30, preferred: 30)
        link?.add(to: .main, forMode: .common)
        wake()
    }
    override func layout() { super.layout(); draw(0) }
    override func viewDidChangeEffectiveAppearance() { draw(0) }
    func wake() { last = CACurrentMediaTime(); link?.isPaused = false }

    @objc private func tick() {
        let now = CACurrentMediaTime(), dt = min(0.1, now - last)
        last = now
        draw(dt)
        if !on && max(me, ai) < 0.005 { link?.isPaused = true }      // nothing moving, nothing spent
    }

    private func draw(_ dt: Double) {
        func ease(_ v: Double, _ goal: Double) -> Double { v + (goal - v) * min(1, dt * (goal > v ? 16 : 6)) }
        me = ease(me, on ? min(1, sqrt(meter.me) * 1.3) : 0)
        ai = ease(ai, on ? min(1, sqrt(meter.ai) * 1.05) : 0)
        if !still { phase += dt * (1.1 + 2.2 * max(me, ai)) }
        let w = bounds.width, mid = bounds.height / 2
        guard w > 0 else { return }
        CATransaction.begin(); CATransaction.setDisableActions(true)
        fade.frame = bounds
        for (i, g) in groups.enumerated() {
            let tall = (mid - 4) * min(1, rest + (i == 0 ? ai : me))
            var tint = CGColor.black
            effectiveAppearance.performAsCurrentDrawingAppearance { tint = g.color.cgColor }
            for (k, t) in g.threads.enumerated() {               // near-parallel threads read as one twisting ribbon
                let p = CGMutablePath(), off = Double(k) * 0.22
                for x in stride(from: 0.0, through: w + 7, by: 8) {
                    let u = min(1, x / w)
                    let y = mid + tall * pow(sin(.pi * u), 1.6) * sin(u * 9 - phase * 1.7 + g.shift + off) * (0.78 + 0.22 * sin(u * 4 + phase + off))
                    x == 0 ? p.move(to: CGPoint(x: x, y: y)) : p.addLine(to: CGPoint(x: x, y: y))
                }
                t.path = p; t.strokeColor = tint
            }
        }
        CATransaction.commit()
    }
}
