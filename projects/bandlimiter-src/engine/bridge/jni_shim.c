// Minimal JNI shim: forwards Java calls to the Go c-shared exports in
// libtun2socks.so. Build (Android/arm64, API 26):
//
//   aarch64-linux-android26-clang -shared -fPIC \
//     -I<jdk>/include -I<jdk>/include/linux \
//     -o libtun2socksjni.so jni_shim.c -L. -ltun2socks
//
// Java side (class app.bandlimiter.TunEngine):
//
//   static { System.loadLibrary("tun2socks"); System.loadLibrary("tun2socksjni"); }
//   private static native int nativeStart(int tunFd, String proxyUrl, int mtu, String logLevel);
//   private static native void nativeStop();
//   private static native String nativeVersion();
#include <jni.h>
#include <stdlib.h>

extern int StartEngine(int tunFd, char *proxyURL, int mtu, char *logLevel);
extern void StopEngine(void);
extern char *EngineVersion(void);

JNIEXPORT jint JNICALL
Java_app_bandlimiter_TunEngine_nativeStart(JNIEnv *env, jclass clazz,
                                           jint tunFd, jstring proxyUrl,
                                           jint mtu, jstring logLevel) {
    const char *proxy = (*env)->GetStringUTFChars(env, proxyUrl, NULL);
    const char *level = (*env)->GetStringUTFChars(env, logLevel, NULL);
    int rc = StartEngine((int)tunFd, (char *)proxy, (int)mtu, (char *)level);
    (*env)->ReleaseStringUTFChars(env, proxyUrl, proxy);
    (*env)->ReleaseStringUTFChars(env, logLevel, level);
    (void)clazz;
    return (jint)rc;
}

JNIEXPORT void JNICALL
Java_app_bandlimiter_TunEngine_nativeStop(JNIEnv *env, jclass clazz) {
    (void)env; (void)clazz;
    StopEngine();
}

JNIEXPORT jstring JNICALL
Java_app_bandlimiter_TunEngine_nativeVersion(JNIEnv *env, jclass clazz) {
    (void)clazz;
    char *v = EngineVersion();
    jstring out = (*env)->NewStringUTF(env, v);
    free(v); // EngineVersion returns a C.CString (malloc'd)
    return out;
}
