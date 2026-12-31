// Draws the app icon: the two-voice ribbon. Usage: swift icon.swift out.png
import AppKit
let n = 1024.0, img = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8, samplesPerPixel: 4,
                                      hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: img)
let box = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 186, yRadius: 186)
NSGradient(starting: NSColor(srgbRed: 0.13, green: 0.16, blue: 0.17, alpha: 1), ending: NSColor(srgbRed: 0.06, green: 0.08, blue: 0.09, alpha: 1))!.draw(in: box, angle: -90)
box.addClip()
for (color, shift) in [(NSColor(srgbRed: 0.27, green: 0.81, blue: 0.76, alpha: 1), 0.0), (NSColor(srgbRed: 1, green: 0.51, blue: 0.35, alpha: 1), Double.pi)] {
    for k in (0..<5).reversed() {
        let p = NSBezierPath(); p.lineWidth = k == 0 ? 30 : 11; p.lineCapStyle = .round; p.lineJoinStyle = .round
        for i in 0...200 {
            let u = Double(i) / 200, y = 512 + 235 * pow(sin(.pi * u), 1.1) * sin(u * 8.6 + shift + Double(k) * 0.24 - 1.2)
            let pt = NSPoint(x: 190 + u * 644, y: y); i == 0 ? p.move(to: pt) : p.line(to: pt)
        }
        color.withAlphaComponent(k == 0 ? 1 : 0.5 - 0.09 * Double(k)).setStroke(); p.stroke()
    }
}
try! img.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
