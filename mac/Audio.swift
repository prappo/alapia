import AppKit
import AVFoundation
import CoreAudio

/// Thin wrappers over the parts of Core Audio we need: who is using sound, the default microphone, one app's sound.
enum Sound {
    static let system = AudioObjectID(kAudioObjectSystemObject)
    /// Virtual microphones: one call each, so callers never hear answers meant for someone else.
    /// `sink` is the device whose sound comes out of this microphone, on `channel` or on all of them.
    struct Cable: Equatable { let uid, name, sink: String, channel: Int? }
    private static let known = ["", "2", "3"].enumerated().map { Cable(uid: "AlapiaMic\($1)_UID", name: $1.isEmpty ? "Alapia" : "Alapia \($1)", sink: "AlapiaVoice_UID", channel: $0) }
        + ["2ch", "16ch"].map { Cable(uid: "BlackHole\($0)_UID", name: "BlackHole \($0)", sink: "BlackHole\($0)_UID", channel: nil) }
    /// Those that are installed, our own first. BlackHole still works for apps that were set to it.
    static var cables: [Cable] { known.filter { device($0.uid) != nil } }
    static func isCable(_ uid: String?) -> Bool { known.contains { $0.uid == uid } }
    /// The Mac's own microphone, or any other that isn't virtual.
    static var anyRealMic: String? {
        if device("BuiltInMicrophoneDevice") != nil { return "BuiltInMicrophoneDevice" }
        return list(kAudioHardwarePropertyDevices).first { d in
            if isCable(text(d, kAudioDevicePropertyDeviceUID)) { return false }      // ours pass for USB ones
            var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams, mScope: kAudioObjectPropertyScopeInput, mElement: kAudioObjectPropertyElementMain), n = UInt32(0)
            return AudioObjectGetPropertyDataSize(d, &a, 0, nil, &n) == noErr && n > 0 && value(d, kAudioDevicePropertyTransportType, UInt32(0)).map { $0 != kAudioDeviceTransportTypeVirtual && $0 != kAudioDeviceTransportTypeAggregate } == true
        }.flatMap { text($0, kAudioDevicePropertyDeviceUID) }
    }
    /// How many microphones our driver shows: several while calls are on, so each gets one to itself, otherwise just one.
    static func showMics(_ n: Int) {
        guard let d = device("AlapiaMic_UID") else { return }
        var a = address(0x6d696373), v = String(n) as CFString        // 'mics'
        if text(d, 0x6d696373) != String(n) { _ = withUnsafePointer(to: &v) { AudioObjectSetPropertyData(d, &a, 0, nil, UInt32(MemoryLayout<CFString>.size), $0) } }
    }

    static func address(_ s: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: s, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    }
    static func value<T>(_ id: AudioObjectID, _ s: AudioObjectPropertySelector, _ start: T) -> T? {
        var a = address(s), v = start, n = UInt32(MemoryLayout<T>.size)
        return withUnsafeMutablePointer(to: &v) { AudioObjectGetPropertyData(id, &a, 0, nil, &n, $0) } == noErr ? v : nil
    }
    static func text(_ id: AudioObjectID, _ s: AudioObjectPropertySelector) -> String? {
        value(id, s, Optional<Unmanaged<CFString>>.none).flatMap { $0 }?.takeRetainedValue() as String?
    }
    static func list(_ s: AudioObjectPropertySelector) -> [AudioObjectID] {
        var a = address(s), n = UInt32(0)
        guard AudioObjectGetPropertyDataSize(system, &a, 0, nil, &n) == noErr, n > 0 else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(n) / MemoryLayout<AudioObjectID>.size)
        return AudioObjectGetPropertyData(system, &a, 0, nil, &n, &ids) == noErr ? ids : []
    }

    // ---- the default microphone
    static var inputUID: String? { value(system, kAudioHardwarePropertyDefaultInputDevice, AudioObjectID(0)).flatMap { text($0, kAudioDevicePropertyDeviceUID) } }
    @discardableResult static func setInput(_ uid: String) -> Bool {
        guard var id = device(uid) else { return false }
        var a = address(kAudioHardwarePropertyDefaultInputDevice)
        return AudioObjectSetPropertyData(system, &a, 0, nil, UInt32(MemoryLayout<AudioObjectID>.size), &id) == noErr
    }

    /// Browsers and Electron apps play sound from helper processes; the family is the app they belong to.
    static func family(_ bundle: String) -> String {
        bundle.range(of: ".helper", options: .caseInsensitive).map { String(bundle[..<$0.lowerBound]) } ?? bundle
    }
    struct User { let id: AudioObjectID, pid: pid_t, family: String, listening, playing: Bool }
    /// Microphones a process is reading from. An app set to one particular microphone never hears the AI.
    static func microphones(_ id: AudioObjectID) -> [String] {
        var a = AudioObjectPropertyAddress(mSelector: kAudioProcessPropertyDevices, mScope: kAudioObjectPropertyScopeInput, mElement: kAudioObjectPropertyElementMain)
        var n = UInt32(0)
        guard AudioObjectGetPropertyDataSize(id, &a, 0, nil, &n) == noErr, n > 0 else { return [] }
        var ids = [AudioObjectID](repeating: 0, count: Int(n) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(id, &a, 0, nil, &n, &ids) == noErr else { return [] }
        return ids.compactMap { text($0, kAudioDevicePropertyDeviceUID) }
    }
    static func device(_ uid: String) -> AudioObjectID? { list(kAudioHardwarePropertyDevices).first { text($0, kAudioDevicePropertyDeviceUID) == uid } }
    static func users() -> [User] {
        list(kAudioHardwarePropertyProcessObjectList).compactMap { id in
            let b = text(id, kAudioProcessPropertyBundleID) ?? ""
            return User(id: id, pid: value(id, kAudioProcessPropertyPID, pid_t(0)) ?? 0, family: family(b), listening: value(id, kAudioProcessPropertyIsRunningInput, UInt32(0)) == 1,
                        playing: value(id, kAudioProcessPropertyIsRunningOutput, UInt32(0)) == 1)
        }
    }
}

/// Listens to one app's sound. Unless `aloud`, that app goes quiet on your speakers for as long as we listen. Gives 16 kHz mono 16-bit samples.
final class Tap: @unchecked Sendable {
    private var tap = AudioObjectID(kAudioObjectUnknown), device = AudioObjectID(kAudioObjectUnknown), proc: AudioDeviceIOProcID?
    private let queue = DispatchQueue(label: "alapia.tap", qos: .userInteractive)

    init(family: String, aloud: Bool, _ got: @escaping (Data) -> Void) throws {
        let ids = Sound.users().filter { $0.family == family }.map(\.id)
        guard !ids.isEmpty else { throw Failure("That app isn't using sound any more.") }
        let d = CATapDescription(monoMixdownOfProcesses: ids)
        d.isPrivate = true
        d.muteBehavior = aloud ? .unmuted : .mutedWhenTapped
        try check(AudioHardwareCreateProcessTap(d, &tap))
        guard var format = Sound.value(tap, kAudioTapPropertyFormat, AudioStreamBasicDescription()),
              let from = AVAudioFormat(streamDescription: &format),
              let to = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true),
              let convert = AVAudioConverter(from: from, to: to) else { stop(); throw Failure("That app's sound can't be read.") }
        let setup: [String: Any] = [
            kAudioAggregateDeviceNameKey: "Alapia call", kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceIsPrivateKey: true, kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: d.uuid.uuidString, kAudioSubTapDriftCompensationKey: true]]]
        do {
            try check(AudioHardwareCreateAggregateDevice(setup as CFDictionary, &device))
            try check(AudioDeviceCreateIOProcIDWithBlock(&proc, device, queue) { _, input, _, _, _ in
                guard let b = AVAudioPCMBuffer(pcmFormat: from, bufferListNoCopy: input, deallocator: nil), b.frameLength > 0,
                      let o = AVAudioPCMBuffer(pcmFormat: to, frameCapacity: AVAudioFrameCount(Double(b.frameLength) * 16000 / from.sampleRate) + 32) else { return }
                var used = false
                convert.convert(to: o, error: nil) { _, status in
                    status.pointee = used ? .noDataNow : .haveData
                    defer { used = true }
                    return used ? nil : b
                }
                if o.frameLength > 0, let p = o.int16ChannelData { got(Data(bytes: p[0], count: Int(o.frameLength) * 2)) }
            })
            try check(AudioDeviceStart(device, proc))
        } catch { stop(); throw error }
    }
    func stop() {
        if device != kAudioObjectUnknown {
            if let proc { AudioDeviceStop(device, proc); AudioDeviceDestroyIOProcID(device, proc) }
            AudioHardwareDestroyAggregateDevice(device); device = AudioObjectID(kAudioObjectUnknown); proc = nil
        }
        if tap != kAudioObjectUnknown { AudioHardwareDestroyProcessTap(tap); tap = AudioObjectID(kAudioObjectUnknown) }
    }
    deinit { stop() }
    struct Failure: LocalizedError { let errorDescription: String?; init(_ s: String) { errorDescription = s } }
    private func check(_ s: OSStatus) throws { if s != noErr { throw Failure("macOS wouldn't share that app's sound (\(s)).") } }
}

/// Passes your real microphone into the virtual one, so other apps hear you as usual while the AI is silent.
final class Passthrough {
    private var device = AudioObjectID(kAudioObjectUnknown), proc: AudioDeviceIOProcID?
    let mic: String

    init?(mic: String, cable: Sound.Cable) {
        self.mic = mic
        let setup: [String: Any] = [                  // one private device made of both, so macOS keeps their clocks together
            kAudioAggregateDeviceNameKey: "Alapia microphone", kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceIsPrivateKey: true, kAudioAggregateDeviceMainSubDeviceKey: mic,
            kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: mic],
                                                    [kAudioSubDeviceUIDKey: cable.sink, kAudioSubDeviceDriftCompensationKey: true]]]
        guard AudioHardwareCreateAggregateDevice(setup as CFDictionary, &device) == noErr else { return nil }
        let only = cable.channel
        let made = AudioDeviceCreateIOProcIDWithBlock(&proc, device, DispatchQueue(label: "alapia.mic", qos: .userInteractive)) { _, input, _, output, _ in
            let i = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input)), o = UnsafeMutableAudioBufferListPointer(output)
            for b in o { if let d = b.mData { memset(d, 0, Int(b.mDataByteSize)) } }
            guard let from = i.first, let to = o.last, let s = from.mData?.assumingMemoryBound(to: Float.self),      // microphone first, virtual one last
                  let d = to.mData?.assumingMemoryBound(to: Float.self), from.mNumberChannels > 0, to.mNumberChannels > 0 else { return }
            let a = Int(from.mNumberChannels), b = Int(to.mNumberChannels)
            for k in 0..<min(Int(from.mDataByteSize) / 4 / a, Int(to.mDataByteSize) / 4 / b) {
                if let only { if only < b { d[k * b + only] = s[k * a] } } else { for c in 0..<b { d[k * b + c] = s[k * a] } }
            }
        }
        guard made == noErr, AudioDeviceStart(device, proc) == noErr else { stop(); return nil }
    }
    func stop() {
        guard device != kAudioObjectUnknown else { return }
        if let proc { AudioDeviceStop(device, proc); AudioDeviceDestroyIOProcID(device, proc) }
        AudioHardwareDestroyAggregateDevice(device)
        device = AudioObjectID(kAudioObjectUnknown); proc = nil
    }
    deinit { stop() }
}
