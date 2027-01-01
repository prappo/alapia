// Runs the driver without installing it: plays the part of macOS and checks what comes out.
#include "AlapiaAudio.c"
#include <stdio.h>
#include <unistd.h>
static int bad; static UInt32 told;
#define CHECK(X) do { if (!(X)) { bad++; printf("FAILED line %d: %s\n", __LINE__, #X); } } while (0)
static OSStatus changed(AudioServerPlugInHostRef h, AudioObjectID o, UInt32 n, const AudioObjectPropertyAddress *a) { told++; return 0; }
static AudioServerPlugInHostInterface fake = { changed };
#define D SELF
#define CALL(F, ...) (*D)->F(D, __VA_ARGS__)
static AudioObjectPropertyAddress at(UInt32 s, UInt32 c) { return (AudioObjectPropertyAddress){ s, c, 0 }; }
static UInt32 u32(AudioObjectID o, UInt32 s, UInt32 c) { AudioObjectPropertyAddress a = at(s, c); UInt32 v = 77, n = 0; CHECK(!CALL(GetPropertyData, o, 0, &a, 0, NULL, 4, &n, &v)); return v; }
static void put(double t, int n) { float *x = calloc(n * CHANNELS, 4); for (int i = 0; i < n * CHANNELS; i++) x[i] = (i % CHANNELS + 1) * .1f; AudioServerPlugInIOCycleInfo k = { 0 }; k.mOutputTime.mSampleTime = t;
    CHECK(!CALL(DoIOOperation, VOICE, VOICE_STREAM, 90, kAudioServerPlugInIOOperationWriteMix, n, &k, x, NULL)); free(x); }
static AudioObjectID mic = MIC; static UInt32 op = kAudioServerPlugInIOOperationReadInput;
static float hear(UInt32 id, double t, int n) { float *x = malloc(n * 4); AudioServerPlugInIOCycleInfo k = { 0 }; k.mInputTime.mSampleTime = t;     // the level, or -1 if it isn't steady
    CHECK(!CALL(DoIOOperation, mic, mic + 1, id, op, n, &k, x, NULL)); float v = x[0]; for (int i = 1; i < n; i++) if (x[i] != v) v = -1; free(x); return v; }
static int near(float a, float b) { return fabsf(a - b) < 1e-6; }
static atomic_int go = 1;
static void *writer(void *x) { double t = 1e6; while (go) { put(t, 512); t += 512; } return NULL; }
static void *reader(void *x) { double t = 1e6; float b[512]; AudioServerPlugInIOCycleInfo k = { 0 }; while (go) { k.mInputTime.mSampleTime = t += 512; CALL(DoIOOperation, MIC, MIC_STREAM, 11, kAudioServerPlugInIOOperationReadInput, 512, &k, b, NULL); } return NULL; }
static void *router(void *x) { for (int i = 0; go; i++) { AudioObjectPropertyAddress a = at(COUNT, 'glob'); CFStringRef s = i & 1 ? CFSTR("4") : CFSTR("1"); CALL(SetPropertyData, MIC, 1, &a, 0, NULL, 8, &s); CALL(StartIO, MIC, 1); CALL(StopIO, MIC, 1); } return NULL; }

int main(void) {
    CHECK(AlapiaAudio_Create(NULL, kAudioServerPlugInTypeUUID) == (void *)D); CHECK(!AlapiaAudio_Create(NULL, IUnknownUUID));
    void *p = NULL; CHECK(CALL(QueryInterface, CFUUIDGetUUIDBytes(kAudioServerPlugInDriverInterfaceUUID), &p) == 0 && p == D);
    CHECK(!CALL(Initialize, &fake));
    // Every question macOS may ask, on every object: sizes agree, and nothing is written past the room given.
    UInt32 sel[] = { 'bcls','clas','stdv','lnam','lmak','ownd','box#','uidb','dev#','uidd','rsrc','uid ','muid','tran','akin','clkd','livn','goin','dflt','sflt','ltnc','stm#','ctrl','saft','nsrt','nsr#','hidn','dch2','srnd','ring','cust',COUNT,'sact','sdir','term','schn','sfmt','pft ','sfma','pfta','zzzz' };
    int asked = 0;
    for (AudioObjectID o = 0; o < 14; o++) for (int s = 0; s < (int)(sizeof sel / 4); s++) for (int c = 0; c < 3; c++) {
        AudioObjectPropertyAddress a = at(sel[s], (UInt32[]){ 'glob', 'inpt', 'outp' }[c]); UInt32 n = 0, m = 0;
        if (!CALL(HasProperty, o, 0, &a)) { CHECK(CALL(GetPropertyDataSize, o, 0, &a, 0, NULL, &n)); continue; }
        CHECK(!CALL(GetPropertyDataSize, o, 0, &a, 0, NULL, &n));
        for (UInt32 room = 0; room <= n; room += n < 4 ? 1 : 4) { unsigned char *b = malloc(room + 8); memset(b, 0xEE, room + 8); m = 0; OSStatus r = CALL(GetPropertyData, o, 0, &a, 0, NULL, room, &m, b);
            for (int i = 0; i < 8; i++) CHECK(b[room + i] == 0xEE); if (room == n) CHECK(!r && m == n); free(b); asked++; }
    }
    CHECK(u32(MIC, 'dflt', 'inpt') == 1 && u32(MIC + 6, 'dflt', 'inpt') == 1); CHECK(u32(MIC, 'dflt', 'outp') == 0); CHECK(u32(VOICE, 'dflt', 'outp') == 0); CHECK(u32(VOICE, 'dflt', 'inpt') == 0); CHECK(u32(MIC, 'tran', 'glob') == 'usb ' && u32(VOICE, 'tran', 'glob') == 'virt');
    // Who hears what: microphone n plays channel n, and nothing else.
    put(1000, 512); for (int i = 0; i < MICS; i++) { mic = MIC + 2 * i; CHECK(near(hear(12, 1000, 512), .1f * (i + 1))); }
    CHECK(hear(11, 1000 + RING, 512) == 0); CHECK(hear(11, 5000, 512) == 0); CHECK(hear(11, -600, 512) == 0);        // old sound never comes back round
    mic = MIC; put(RING - 100, 512); CHECK(near(hear(12, RING - 100, 512), .1f));
    { AudioObjectPropertyAddress a = at(COUNT, 'glob'), l = at('dev#', 'glob'); UInt32 n; CFStringRef s = CFSTR("3"); CHECK(!CALL(SetPropertyData, MIC, 1, &a, 0, NULL, 8, &s)); CHECK(!CALL(GetPropertyDataSize, PLUGIN, 0, &l, 0, NULL, &n) && n == 16); CHECK(told == 2);
      s = CFSTR("5"); CHECK(CALL(SetPropertyData, MIC, 1, &a, 0, NULL, 8, &s)); s = CFSTR("x"); CHECK(CALL(SetPropertyData, MIC, 1, &a, 0, NULL, 8, &s));
      CFTypeRef junk = kCFBooleanTrue; CHECK(CALL(SetPropertyData, MIC, 1, &a, 0, NULL, sizeof junk, &junk)); CHECK(CALL(SetPropertyData, VOICE, 1, &a, 0, NULL, sizeof junk, &junk)); }
    // The clock: steady, never backwards, the same for both devices.
    double s0, s1; UInt64 h0, h1, seed; CALL(GetZeroTimeStamp, MIC, 0, &s0, &h0, &seed); usleep(700000); CALL(GetZeroTimeStamp, VOICE, 0, &s1, &h1, &seed);
    CHECK(s1 - s0 >= PERIOD && fabs((h1 - h0) / ticksPerFrame - (s1 - s0)) < 1); CHECK(h1 <= mach_absolute_time());
    CHECK(!CALL(StartIO, MIC, 11)); CHECK(u32(MIC, 'goin', 'glob') == 1); CHECK(u32(VOICE, 'goin', 'glob') == 0); CHECK(!CALL(StopIO, MIC, 11)); CHECK(!CALL(StopIO, MIC, 11)); CHECK(u32(MIC, 'goin', 'glob') == 0);
    pthread_t t[4]; pthread_create(&t[0], 0, writer, 0); pthread_create(&t[1], 0, reader, 0); pthread_create(&t[2], 0, reader, 0); pthread_create(&t[3], 0, router, 0); sleep(3); go = 0; for (int i = 0; i < 4; i++) pthread_join(t[i], NULL);
    printf("%d questions, %s\n", asked, bad ? "SOME CHECKS FAILED" : "all checks passed"); return bad > 0;
}
