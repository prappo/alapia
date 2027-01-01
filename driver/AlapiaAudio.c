// Alapia's virtual microphone: a Core Audio server plug-in, run by macOS in its own sandboxed process.
//
// "Alapia", "Alapia 2"... are the microphones apps listen to. "Alapia Voice" is where Alapia puts sound in: microphone 1
// plays its channel 0, microphone 2 its channel 1, and so on. How many microphones there are is the property 'mics'.
//
// Every call needs a microphone to itself: macOS gives all apps on one microphone the same buffer, so trying to serve
// each app its own sound there mixes the calls together (measured, at ReadInput and at ProcessInput).
#include <CoreAudio/AudioServerPlugIn.h>
#include <mach/mach_time.h>
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

enum { PLUGIN = kAudioObjectPlugInObject, VOICE, VOICE_STREAM, MIC, MIC_STREAM, MICS = 4 };       // microphone i is MIC + 2i
enum { RATE = 48000, CHANNELS = 8, PERIOD = 16384, RING = PERIOD * 4 };
#define COUNT 'mics'

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;     // never taken on the sound thread
static AudioServerPlugInHostRef host;
static _Atomic UInt32 refs = 1;
static UInt32 running[MICS + 1];                             // voice, then each microphone
static _Atomic int mics = 1;
static UInt64 anchor;                                        // both devices share one clock, so sound lines up between them
static double ticksPerFrame;
static float ring[RING][CHANNELS];
static _Atomic SInt64 stamp[RING];                           // which moment each slot holds: old sound is never replayed

static AudioServerPlugInDriverInterface table;
static AudioServerPlugInDriverInterface *tableRef = &table;
#define SELF ((AudioServerPlugInDriverRef)&tableRef)

static int isMic(AudioObjectID o) { return o >= MIC && o < MIC + 2 * MICS && !((o - MIC) & 1); }
static int isMicStream(AudioObjectID o) { return o > MIC && isMic(o - 1); }
static int slot(AudioObjectID o) { return o == VOICE ? 0 : 1 + (o - MIC) / 2; }

// ---- COM plumbing
static HRESULT query(void *d, REFIID iid, LPVOID *out) {
    CFUUIDRef u = CFUUIDCreateFromUUIDBytes(NULL, iid);
    Boolean ok = CFEqual(u, IUnknownUUID) || CFEqual(u, kAudioServerPlugInDriverInterfaceUUID);
    CFRelease(u);
    if (!out) return kAudioHardwareIllegalOperationError;
    if (!ok) { *out = NULL; return E_NOINTERFACE; }
    atomic_fetch_add(&refs, 1);
    *out = SELF;
    return S_OK;
}
static ULONG addRef(void *d) { return atomic_fetch_add(&refs, 1) + 1; }
static ULONG release(void *d) { UInt32 n = atomic_load(&refs); return n ? atomic_fetch_sub(&refs, 1) - 1 : 0; }

static OSStatus initialize(AudioServerPlugInDriverRef d, AudioServerPlugInHostRef h) {
    host = h;
    mach_timebase_info_data_t t; mach_timebase_info(&t);
    ticksPerFrame = 1e9 * t.denom / t.numer / RATE;
    anchor = mach_absolute_time();
    for (int i = 0; i < RING; i++) atomic_store_explicit(&stamp[i], -1, memory_order_relaxed);
    return 0;
}
static OSStatus createDevice(AudioServerPlugInDriverRef d, CFDictionaryRef x, const AudioServerPlugInClientInfo *c, AudioObjectID *o) { return kAudioHardwareUnsupportedOperationError; }
static OSStatus destroyDevice(AudioServerPlugInDriverRef d, AudioObjectID o) { return kAudioHardwareUnsupportedOperationError; }

static OSStatus client(AudioServerPlugInDriverRef d, AudioObjectID o, const AudioServerPlugInClientInfo *c) { return isMic(o) || o == VOICE ? 0 : kAudioHardwareBadObjectError; }
static OSStatus configChange(AudioServerPlugInDriverRef d, AudioObjectID o, UInt64 a, void *i) { return 0; }

// ---- properties
static AudioStreamBasicDescription format(int voice) {
    UInt32 n = voice ? CHANNELS : 1;
    return (AudioStreamBasicDescription){ RATE, kAudioFormatLinearPCM, kAudioFormatFlagsNativeFloatPacked, 4 * n, 1, 4 * n, n, 32, 0 };
}
// One place answers everything. With `out` NULL it only reports the size. Lists are cut to what fits, as macOS expects.
static const CFStringRef NAMES[] = { CFSTR("Alapia"), CFSTR("Alapia 2"), CFSTR("Alapia 3"), CFSTR("Alapia 4") };
static const CFStringRef UIDS[] = { CFSTR("AlapiaMic_UID"), CFSTR("AlapiaMic2_UID"), CFSTR("AlapiaMic3_UID"), CFSTR("AlapiaMic4_UID") };
static OSStatus get(AudioObjectID o, const AudioObjectPropertyAddress *a, UInt32 qn, const void *q, UInt32 room, UInt32 *used, void *out) {
    int device = isMic(o) || o == VOICE, stream = isMicStream(o) || o == VOICE_STREAM, voice = o == VOICE || o == VOICE_STREAM;
    if (o != PLUGIN && !device && !stream) return kAudioHardwareBadObjectError;
    int in = a->mScope == kAudioObjectPropertyScopeInput, outS = a->mScope == kAudioObjectPropertyScopeOutput;
    int mine = !(in || outS) || (voice ? outS : in);         // does this device have anything on the side being asked about?
#define FIXED(T, V) do { *used = sizeof(T); if (out) { if (room < sizeof(T)) return kAudioHardwareBadPropertySizeError; *(T *)out = (V); } return 0; } while (0)
#define LIST(T, N, ...) do { T all[] = { __VA_ARGS__ }; UInt32 n = (N) * sizeof(T); if (out && n > room) n = room / sizeof(T) * sizeof(T); *used = n; if (out) memcpy(out, all, n); return 0; } while (0)
#define STRING(S) FIXED(CFStringRef, out ? (S) : NULL)
    switch (a->mSelector) {
    case kAudioObjectPropertyBaseClass: FIXED(AudioClassID, kAudioObjectClassID);
    case kAudioObjectPropertyClass: FIXED(AudioClassID, o == PLUGIN ? kAudioPlugInClassID : device ? kAudioDeviceClassID : kAudioStreamClassID);
    case kAudioObjectPropertyOwner: FIXED(AudioObjectID, o == PLUGIN ? kAudioObjectUnknown : device ? PLUGIN : o - 1);
    case kAudioObjectPropertyManufacturer: if (stream) break; STRING(CFSTR("Alapia"));
    case kAudioObjectPropertyName: STRING(o == PLUGIN ? CFSTR("Alapia Audio") : voice ? CFSTR("Alapia Voice") : NAMES[(o - MIC) / 2]);
    case kAudioObjectPropertyOwnedObjects:
        if (o == PLUGIN) LIST(AudioObjectID, 1u + mics, VOICE, MIC, MIC + 2, MIC + 4, MIC + 6);
        LIST(AudioObjectID, device && mine ? 1 : 0, o + 1);
    }
    if (o == PLUGIN) switch (a->mSelector) {
    case kAudioPlugInPropertyBoxList: LIST(AudioObjectID, 0, 0);
    case kAudioPlugInPropertyTranslateUIDToBox: FIXED(AudioObjectID, kAudioObjectUnknown);
    case kAudioPlugInPropertyDeviceList: LIST(AudioObjectID, 1u + mics, VOICE, MIC, MIC + 2, MIC + 4, MIC + 6);
    case kAudioPlugInPropertyTranslateUIDToDevice: {
        CFStringRef s = qn == sizeof(CFStringRef) && q ? *(CFStringRef *)q : NULL;
        AudioObjectID found = s && CFEqual(s, CFSTR("AlapiaVoice_UID")) ? VOICE : kAudioObjectUnknown;
        for (int i = 0; s && i < mics; i++) if (CFEqual(s, UIDS[i])) found = MIC + 2 * i;
        FIXED(AudioObjectID, found); }
    case kAudioPlugInPropertyResourceBundle: STRING(CFSTR(""));
    }
    if (device) switch (a->mSelector) {
    case kAudioDevicePropertyDeviceUID: STRING(voice ? CFSTR("AlapiaVoice_UID") : UIDS[(o - MIC) / 2]);
    case kAudioDevicePropertyModelUID: STRING(CFSTR("AlapiaAudio"));
    case kAudioDevicePropertyTransportType: FIXED(UInt32, voice ? kAudioDeviceTransportTypeVirtual : kAudioDeviceTransportTypeUSB);     // WhatsApp refuses microphones that say they're virtual
    case kAudioDevicePropertyRelatedDevices: LIST(AudioObjectID, 1, o);
    case kAudioDevicePropertyClockDomain: FIXED(UInt32, 'Alap');
    case kAudioDevicePropertyDeviceIsAlive: FIXED(UInt32, 1);
    case kAudioDevicePropertyDeviceIsRunning: { pthread_mutex_lock(&lock); UInt32 r = running[slot(o)] > 0; pthread_mutex_unlock(&lock); FIXED(UInt32, r); }
    case kAudioDevicePropertyDeviceCanBeDefaultDevice: FIXED(UInt32, !voice && in);     // never offered as the Mac's speaker
    case kAudioDevicePropertyDeviceCanBeDefaultSystemDevice: FIXED(UInt32, 0);
    case kAudioDevicePropertyLatency: FIXED(UInt32, 0);
    case kAudioDevicePropertyStreams: LIST(AudioObjectID, mine ? 1 : 0, o + 1);
    case kAudioObjectPropertyControlList: LIST(AudioObjectID, 0, 0);
    case kAudioDevicePropertySafetyOffset: FIXED(UInt32, 0);
    case kAudioDevicePropertyNominalSampleRate: FIXED(Float64, RATE);
    case kAudioDevicePropertyAvailableNominalSampleRates: LIST(AudioValueRange, 1, { RATE, RATE });
    case kAudioDevicePropertyIsHidden: FIXED(UInt32, 0);
    case kAudioDevicePropertyPreferredChannelsForStereo: LIST(UInt32, 2, 1, voice ? 2 : 1);
    case kAudioDevicePropertyPreferredChannelLayout: {
        UInt32 n = voice ? CHANNELS : 1, bytes = offsetof(AudioChannelLayout, mChannelDescriptions) + n * sizeof(AudioChannelDescription);
        *used = bytes;
        if (out) {
            if (room < bytes) return kAudioHardwareBadPropertySizeError;
            AudioChannelLayout *l = out; memset(l, 0, bytes);
            l->mChannelLayoutTag = kAudioChannelLayoutTag_UseChannelDescriptions; l->mNumberChannelDescriptions = n;
            for (UInt32 i = 0; i < n; i++) l->mChannelDescriptions[i].mChannelLabel = voice ? kAudioChannelLabel_Discrete_0 + i : kAudioChannelLabel_Mono;
        }
        return 0; }
    case kAudioDevicePropertyZeroTimeStampPeriod: FIXED(UInt32, PERIOD);
    case kAudioObjectPropertyCustomPropertyInfoList: LIST(AudioServerPlugInCustomPropertyInfo, o == MIC,
        { COUNT, kAudioServerPlugInCustomPropertyDataTypeCFString, kAudioServerPlugInCustomPropertyDataTypeNone });
    case COUNT: if (o != MIC) break; STRING(CFStringCreateWithFormat(NULL, NULL, CFSTR("%d"), mics));
    }
    if (stream) switch (a->mSelector) {
    case kAudioStreamPropertyIsActive: FIXED(UInt32, 1);
    case kAudioStreamPropertyDirection: FIXED(UInt32, !voice);
    case kAudioStreamPropertyTerminalType: FIXED(UInt32, voice ? kAudioStreamTerminalTypeLine : kAudioStreamTerminalTypeMicrophone);
    case kAudioStreamPropertyStartingChannel: FIXED(UInt32, 1);
    case kAudioStreamPropertyLatency: FIXED(UInt32, 0);
    case kAudioStreamPropertyVirtualFormat: case kAudioStreamPropertyPhysicalFormat: FIXED(AudioStreamBasicDescription, format(voice));
    case kAudioStreamPropertyAvailableVirtualFormats: case kAudioStreamPropertyAvailablePhysicalFormats:
        LIST(AudioStreamRangedDescription, 1, { format(voice), { RATE, RATE } });
    }
    return kAudioHardwareUnknownPropertyError;
}
static Boolean has(AudioServerPlugInDriverRef d, AudioObjectID o, pid_t p, const AudioObjectPropertyAddress *a) { UInt32 n; return a && get(o, a, 0, NULL, 0, &n, NULL) == 0; }
static OSStatus settable(AudioServerPlugInDriverRef d, AudioObjectID o, pid_t p, const AudioObjectPropertyAddress *a, Boolean *out) {
    UInt32 n; OSStatus r = get(o, a, 0, NULL, 0, &n, NULL);
    if (r) return r;
    *out = a->mSelector == COUNT || a->mSelector == kAudioDevicePropertyNominalSampleRate || a->mSelector == kAudioStreamPropertyIsActive
        || a->mSelector == kAudioStreamPropertyVirtualFormat || a->mSelector == kAudioStreamPropertyPhysicalFormat;
    return 0;
}
static OSStatus sizeOf(AudioServerPlugInDriverRef d, AudioObjectID o, pid_t p, const AudioObjectPropertyAddress *a, UInt32 qn, const void *q, UInt32 *n) { return get(o, a, qn, q, 0, n, NULL); }
static OSStatus getData(AudioServerPlugInDriverRef d, AudioObjectID o, pid_t p, const AudioObjectPropertyAddress *a, UInt32 qn, const void *q, UInt32 room, UInt32 *used, void *out) {
    return out ? get(o, a, qn, q, room, used, out) : kAudioHardwareIllegalOperationError;
}
static OSStatus setData(AudioServerPlugInDriverRef d, AudioObjectID o, pid_t p, const AudioObjectPropertyAddress *a, UInt32 qn, const void *q, UInt32 n, const void *in) {
    Boolean ok = 0; OSStatus r = settable(d, o, p, a, &ok);
    if (r) return r;
    if (!ok) return kAudioHardwareUnsupportedOperationError;
    switch (a->mSelector) {
    case COUNT: {
        if (n != sizeof(CFStringRef) || !*(CFStringRef *)in || CFGetTypeID(*(CFStringRef *)in) != CFStringGetTypeID()) return kAudioHardwareBadPropertySizeError;
        int v = CFStringGetIntValue(*(CFStringRef *)in);
        if (v < 1 || v > MICS) return kAudioHardwareIllegalOperationError;
        if (mics != v) {
            mics = v;
            AudioObjectPropertyAddress all[] = { { kAudioPlugInPropertyDeviceList, kAudioObjectPropertyScopeGlobal, 0 }, { kAudioObjectPropertyOwnedObjects, kAudioObjectPropertyScopeGlobal, 0 } };
            if (host) host->PropertiesChanged(host, PLUGIN, 2, all);
        }
        if (host) host->PropertiesChanged(host, o, 1, a);
        return 0; }
    case kAudioDevicePropertyNominalSampleRate:              // one rate only; macOS converts for apps that want another
        if (n != sizeof(Float64)) return kAudioHardwareBadPropertySizeError;
        return *(Float64 *)in == RATE ? 0 : kAudioHardwareIllegalOperationError;
    case kAudioStreamPropertyVirtualFormat: case kAudioStreamPropertyPhysicalFormat: {
        if (n != sizeof(AudioStreamBasicDescription)) return kAudioHardwareBadPropertySizeError;
        const AudioStreamBasicDescription *f = in, g = format(o == VOICE_STREAM);
        return f->mSampleRate == g.mSampleRate && f->mFormatID == g.mFormatID && f->mChannelsPerFrame == g.mChannelsPerFrame && f->mBitsPerChannel == 32 ? 0 : kAudioDeviceUnsupportedFormatError; }
    }
    return 0;
}

// ---- sound
static OSStatus startIO(AudioServerPlugInDriverRef d, AudioObjectID o, UInt32 c) {
    if (!isMic(o) && o != VOICE) return kAudioHardwareBadObjectError;
    pthread_mutex_lock(&lock); running[slot(o)]++; pthread_mutex_unlock(&lock);
    return 0;
}
static OSStatus stopIO(AudioServerPlugInDriverRef d, AudioObjectID o, UInt32 c) {
    if (!isMic(o) && o != VOICE) return kAudioHardwareBadObjectError;
    pthread_mutex_lock(&lock); if (running[slot(o)]) running[slot(o)]--; pthread_mutex_unlock(&lock);
    return 0;
}
static OSStatus zeroTime(AudioServerPlugInDriverRef d, AudioObjectID o, UInt32 c, Float64 *sample, UInt64 *hostTime, UInt64 *seed) {
    if (!isMic(o) && o != VOICE) return kAudioHardwareBadObjectError;
    UInt64 n = (UInt64)((mach_absolute_time() - anchor) / (ticksPerFrame * PERIOD));
    *sample = (Float64)n * PERIOD; *hostTime = anchor + (UInt64)(n * (ticksPerFrame * PERIOD)); *seed = 1;
    return 0;
}
static OSStatus willDo(AudioServerPlugInDriverRef d, AudioObjectID o, UInt32 c, UInt32 op, Boolean *will, Boolean *inPlace) {
    *will = o == VOICE ? op == kAudioServerPlugInIOOperationWriteMix : op == kAudioServerPlugInIOOperationReadInput;
    *inPlace = 1;
    return 0;
}
static OSStatus around(AudioServerPlugInDriverRef d, AudioObjectID o, UInt32 c, UInt32 op, UInt32 n, const AudioServerPlugInIOCycleInfo *i) { return 0; }
static OSStatus doIO(AudioServerPlugInDriverRef d, AudioObjectID o, AudioObjectID s, UInt32 c, UInt32 op, UInt32 n, const AudioServerPlugInIOCycleInfo *info, void *main, void *second) {
    if (o == VOICE && op == kAudioServerPlugInIOOperationWriteMix) {
        SInt64 t = llrint(info->mOutputTime.mSampleTime); const float *x = main;
        for (UInt32 i = 0; i < n; i++, t++) {
            if (t < 0) continue;
            UInt32 k = (UInt64)t % RING;
            atomic_store_explicit(&stamp[k], -1, memory_order_release);
            memcpy(ring[k], x + i * CHANNELS, sizeof ring[k]);
            atomic_store_explicit(&stamp[k], t, memory_order_release);
        }
    } else if (isMic(o) && op == kAudioServerPlugInIOOperationReadInput) {
        SInt64 t = llrint(info->mInputTime.mSampleTime); int channel = (o - MIC) / 2; float *x = main;
        for (UInt32 i = 0; i < n; i++, t++) {
            UInt32 k = (UInt64)t % RING;
            x[i] = t >= 0 && atomic_load_explicit(&stamp[k], memory_order_acquire) == t ? ring[k][channel] : 0;
        }
    }
    return 0;
}

static AudioServerPlugInDriverInterface table = { NULL, query, addRef, release, initialize, createDevice, destroyDevice, client, client,
    configChange, configChange, has, settable, sizeOf, getData, setData, startIO, stopIO, zeroTime, willDo, around, doIO, around };

__attribute__((visibility("default"))) void *AlapiaAudio_Create(CFAllocatorRef a, CFUUIDRef type) {
    return CFEqual(type, kAudioServerPlugInTypeUUID) ? SELF : NULL;
}
