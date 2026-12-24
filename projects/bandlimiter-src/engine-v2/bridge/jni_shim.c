//go:build ignore

/*
 * JNI shim: forwards Java calls from app.bandlimiter.TunEngine to the Go
 * c-shared exports in libtun2socks.so, and bridges Go -> Java UID resolution
 * callbacks (ConnectivityManager.getConnectionOwnerUid).
 *
 * Build (Android/arm64, API 26):
 *   aarch64-linux-android26-clang -shared -fPIC -Wall -Wextra -Werror
 *     -I<jdk>/include -I<jdk>/include/linux
 *     -o libtun2socksjni.so ../bridge/jni_shim.c -L. -ltun2socks
 *
 * Note: The top-line "//go:build ignore" prevents cmd/go from compiling this
 * file into libtun2socks.so or during host "go test ./...".
 */
#include <jni.h>
#include <pthread.h>
#include <stddef.h>
#include <stdlib.h>

/* Legacy v0.6/v0.7.2 exports from libtun2socks.so */
extern int StartEngine(int tunFd, char *proxyURL, int mtu, char *logLevel);
extern void StopEngine(void);
extern char *EngineVersion(void);
extern void FreeCString(char *s);

/* v2 Direct engine exports from libtun2socks.so */
extern int V2ApiVersion(void);
extern void RegisterUidResolver(void *fn);
extern int StartDirectEngine(int tunFd, int mtu, long long defaultDownBps, long long defaultUpBps);
extern void StopDirectEngine(void);
extern void SetUidRate(int uid, long long downBps, long long upBps);
extern void SetDefaultRate(long long downBps, long long upBps);
extern void SetUidBurst(int uid, long long downBurstBytes, long long upBurstBytes);
extern void SetDefaultBurst(long long downBurstBytes, long long upBurstBytes);
extern void GetDirectStats(long long *out6);
extern void GetDirectStatsV2(long long *out12);
extern void GetUidStats(int uid, long long *out8);

static JavaVM *g_jvm = NULL;
static pthread_mutex_t g_jni_mu = PTHREAD_MUTEX_INITIALIZER;
static jobject g_resolver_obj = NULL;
static jmethodID g_resolve_mid = NULL;

static pthread_once_t g_key_once = PTHREAD_ONCE_INIT;
static pthread_key_t g_detach_key;
static int g_key_ready = 0;

static void detach_thread_destructor(void *val) {
    if (val != NULL) {
        pthread_mutex_lock(&g_jni_mu);
        JavaVM *vm = g_jvm;
        pthread_mutex_unlock(&g_jni_mu);
        if (vm != NULL) {
            (*vm)->DetachCurrentThread(vm);
        }
    }
}

static void init_detach_key(void) {
    if (pthread_key_create(&g_detach_key, detach_thread_destructor) == 0) {
        g_key_ready = 1;
    }
}

JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *reserved) {
    (void)reserved;
    pthread_mutex_lock(&g_jni_mu);
    g_jvm = vm;
    pthread_mutex_unlock(&g_jni_mu);
    pthread_once(&g_key_once, init_detach_key);
    return JNI_VERSION_1_6;
}

static int bl_resolve_uid(
    int protocol,
    const unsigned char *local_ip, int local_ip_len, int local_port,
    const unsigned char *remote_ip, int remote_ip_len, int remote_port) {
    if (local_ip == NULL || remote_ip == NULL) {
        return -1;
    }
    if ((local_ip_len != 4 && local_ip_len != 16) ||
        (remote_ip_len != 4 && remote_ip_len != 16)) {
        return -1;
    }

    pthread_mutex_lock(&g_jni_mu);
    JavaVM *vm = g_jvm;
    pthread_mutex_unlock(&g_jni_mu);
    if (vm == NULL) {
        return -1;
    }

    JNIEnv *env = NULL;
    int detach_after = 0;
    jint env_rc = (*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6);
    if (env_rc == JNI_EDETACHED) {
#ifdef _JAVASOFT_JNI_H_
        void *attached_env = NULL;
        jint attach_rc = (*vm)->AttachCurrentThreadAsDaemon(vm, &attached_env, NULL);
        env = (JNIEnv *)attached_env;
#else
        jint attach_rc = (*vm)->AttachCurrentThreadAsDaemon(vm, &env, NULL);
#endif
        if (attach_rc != JNI_OK || env == NULL) {
            return -1;
        }
        /* Keep Go worker OS threads attached as daemons until thread exit via TLS
         * destructor; fall back to immediate detach if TLS registration fails. */
        if (!g_key_ready || pthread_setspecific(g_detach_key, (void *)1) != 0) {
            detach_after = 1;
        }
    } else if (env_rc != JNI_OK || env == NULL) {
        return -1;
    }

    jobject local_resolver = NULL;
    jmethodID mid = NULL;
    pthread_mutex_lock(&g_jni_mu);
    if (g_resolver_obj != NULL && g_resolve_mid != NULL) {
        local_resolver = (*env)->NewLocalRef(env, g_resolver_obj);
        mid = g_resolve_mid;
    }
    pthread_mutex_unlock(&g_jni_mu);

    if (local_resolver == NULL || mid == NULL) {
        if (local_resolver != NULL) {
            (*env)->DeleteLocalRef(env, local_resolver);
        }
        if (detach_after) {
            (*vm)->DetachCurrentThread(vm);
        }
        return -1;
    }

    int uid = -1;
    jbyteArray local_arr = (*env)->NewByteArray(env, (jsize)local_ip_len);
    jbyteArray remote_arr = NULL;
    if (local_arr == NULL || (*env)->ExceptionCheck(env)) {
        if ((*env)->ExceptionCheck(env)) {
            (*env)->ExceptionClear(env);
        }
    } else {
        remote_arr = (*env)->NewByteArray(env, (jsize)remote_ip_len);
        if (remote_arr == NULL || (*env)->ExceptionCheck(env)) {
            if ((*env)->ExceptionCheck(env)) {
                (*env)->ExceptionClear(env);
            }
        } else {
            (*env)->SetByteArrayRegion(env, local_arr, 0, (jsize)local_ip_len, (const jbyte *)local_ip);
            if ((*env)->ExceptionCheck(env)) {
                (*env)->ExceptionClear(env);
            } else {
                (*env)->SetByteArrayRegion(env, remote_arr, 0, (jsize)remote_ip_len, (const jbyte *)remote_ip);
                if ((*env)->ExceptionCheck(env)) {
                    (*env)->ExceptionClear(env);
                } else {
                    jint res = (*env)->CallIntMethod(
                        env, local_resolver, mid,
                        (jint)protocol, local_arr, (jint)local_port, remote_arr, (jint)remote_port);
                    if ((*env)->ExceptionCheck(env)) {
                        (*env)->ExceptionClear(env);
                        uid = -1;
                    } else {
                        uid = (int)res;
                    }
                }
            }
        }
    }

    if (local_arr != NULL) {
        (*env)->DeleteLocalRef(env, local_arr);
    }
    if (remote_arr != NULL) {
        (*env)->DeleteLocalRef(env, remote_arr);
    }
    (*env)->DeleteLocalRef(env, local_resolver);

    if (detach_after) {
        (*vm)->DetachCurrentThread(vm);
    }
    return uid;
}

/* ---------- Legacy v0.6 / v0.7.2 JNI Exports ---------- */

JNIEXPORT jint JNICALL
Java_app_bandlimiter_TunEngine_nativeStart(JNIEnv *env, jclass clazz,
                                           jint tunFd, jstring proxyUrl,
                                           jint mtu, jstring logLevel) {
    (void)clazz;
    if (proxyUrl == NULL) {
        return (jint)-3;
    }
    if (logLevel == NULL) {
        return (jint)-4;
    }
    const char *proxy = (*env)->GetStringUTFChars(env, proxyUrl, NULL);
    if (proxy == NULL) {
        return (jint)-8; /* OOM */
    }
    const char *level = (*env)->GetStringUTFChars(env, logLevel, NULL);
    if (level == NULL) {
        (*env)->ReleaseStringUTFChars(env, proxyUrl, proxy);
        return (jint)-8; /* OOM */
    }
    int rc = StartEngine((int)tunFd, (char *)proxy, (int)mtu, (char *)level);
    (*env)->ReleaseStringUTFChars(env, proxyUrl, proxy);
    (*env)->ReleaseStringUTFChars(env, logLevel, level);
    return (jint)rc;
}

JNIEXPORT void JNICALL
Java_app_bandlimiter_TunEngine_nativeStop(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    StopEngine();
}

JNIEXPORT jstring JNICALL
Java_app_bandlimiter_TunEngine_nativeVersion(JNIEnv *env, jclass clazz) {
    (void)clazz;
    char *v = EngineVersion();
    if (v == NULL) {
        return NULL;
    }
    jstring out = (*env)->NewStringUTF(env, v);
    FreeCString(v);
    return out;
}

/* ---------- v2 Direct Engine JNI Exports ---------- */

JNIEXPORT jint JNICALL
Java_app_bandlimiter_TunEngine_nativeV2ApiVersion(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    return (jint)V2ApiVersion();
}

JNIEXPORT jboolean JNICALL
Java_app_bandlimiter_TunEngine_nativeSetUidResolver(JNIEnv *env, jclass clazz,
                                                    jobject resolver) {
    (void)clazz;
    JavaVM *vm = NULL;
    if ((*env)->GetJavaVM(env, &vm) == JNI_OK && vm != NULL) {
        pthread_mutex_lock(&g_jni_mu);
        if (g_jvm == NULL) {
            g_jvm = vm;
        }
        pthread_mutex_unlock(&g_jni_mu);
        pthread_once(&g_key_once, init_detach_key);
    }

    jobject new_global = NULL;
    jmethodID new_mid = NULL;

    if (resolver != NULL) {
        jclass cls = (*env)->GetObjectClass(env, resolver);
        if (cls == NULL || (*env)->ExceptionCheck(env)) {
            if ((*env)->ExceptionCheck(env)) {
                (*env)->ExceptionClear(env);
            }
            if (cls != NULL) {
                (*env)->DeleteLocalRef(env, cls);
            }
            return JNI_FALSE;
        }
        new_mid = (*env)->GetMethodID(env, cls, "resolveUid", "(I[BI[BI)I");
        (*env)->DeleteLocalRef(env, cls);
        if (new_mid == NULL || (*env)->ExceptionCheck(env)) {
            if ((*env)->ExceptionCheck(env)) {
                (*env)->ExceptionClear(env);
            }
            return JNI_FALSE;
        }
        new_global = (*env)->NewGlobalRef(env, resolver);
        if (new_global == NULL || (*env)->ExceptionCheck(env)) {
            if ((*env)->ExceptionCheck(env)) {
                (*env)->ExceptionClear(env);
            }
            if (new_global != NULL) {
                (*env)->DeleteGlobalRef(env, new_global);
            }
            return JNI_FALSE;
        }
    }

    /* Update g_resolver_obj and RegisterUidResolver atomically under g_jni_mu
     * to prevent concurrent callers from inverting the two states.
     * Deadlock-free: bl_invoke_uid_resolver releases g_resolver_mu before invoking
     * bl_resolve_uid, so lock order is strictly g_jni_mu -> g_resolver_mu. */
    jobject old_global = NULL;
    pthread_mutex_lock(&g_jni_mu);
    old_global = g_resolver_obj;
    g_resolver_obj = new_global;
    g_resolve_mid = new_mid;
    RegisterUidResolver(new_global != NULL ? (void *)bl_resolve_uid : NULL);
    pthread_mutex_unlock(&g_jni_mu);

    if (old_global != NULL) {
        (*env)->DeleteGlobalRef(env, old_global);
    }
    return JNI_TRUE;
}

JNIEXPORT jint JNICALL
Java_app_bandlimiter_TunEngine_nativeStartDirect(JNIEnv *env, jclass clazz,
                                                 jint tunFd, jint mtu,
                                                 jlong defaultDownBps,
                                                 jlong defaultUpBps) {
    (void)env;
    (void)clazz;
    int rc = StartDirectEngine((int)tunFd, (int)mtu,
                               (long long)defaultDownBps,
                               (long long)defaultUpBps);
    return (jint)rc;
}

JNIEXPORT void JNICALL
Java_app_bandlimiter_TunEngine_nativeStopDirect(JNIEnv *env, jclass clazz) {
    (void)env;
    (void)clazz;
    StopDirectEngine();
}

JNIEXPORT void JNICALL
Java_app_bandlimiter_TunEngine_nativeSetUidRate(JNIEnv *env, jclass clazz,
                                                jint uid,
                                                jlong downBps,
                                                jlong upBps) {
    (void)env;
    (void)clazz;
    SetUidRate((int)uid, (long long)downBps, (long long)upBps);
}

JNIEXPORT void JNICALL
Java_app_bandlimiter_TunEngine_nativeSetDefaultRate(JNIEnv *env, jclass clazz,
                                                    jlong downBps,
                                                    jlong upBps) {
    (void)env;
    (void)clazz;
    SetDefaultRate((long long)downBps, (long long)upBps);
}

JNIEXPORT void JNICALL
Java_app_bandlimiter_TunEngine_nativeSetUidBurst(JNIEnv *env, jclass clazz,
                                                 jint uid,
                                                 jlong downBurstBytes,
                                                 jlong upBurstBytes) {
    (void)env;
    (void)clazz;
    SetUidBurst((int)uid, (long long)downBurstBytes, (long long)upBurstBytes);
}

JNIEXPORT void JNICALL
Java_app_bandlimiter_TunEngine_nativeSetDefaultBurst(JNIEnv *env, jclass clazz,
                                                     jlong downBurstBytes,
                                                     jlong upBurstBytes) {
    (void)env;
    (void)clazz;
    SetDefaultBurst((long long)downBurstBytes, (long long)upBurstBytes);
}

JNIEXPORT jboolean JNICALL
Java_app_bandlimiter_TunEngine_nativeGetDirectStats(JNIEnv *env, jclass clazz,
                                                    jlongArray outStats) {
    (void)clazz;
    if (outStats == NULL) {
        return JNI_FALSE;
    }
    jsize len = (*env)->GetArrayLength(env, outStats);
    if (len < 6) {
        return JNI_FALSE;
    }
    long long raw[6] = {0, 0, 0, 0, 0, 0};
    GetDirectStats(raw);

    jlong tmp[6];
    for (int i = 0; i < 6; i++) {
        tmp[i] = (jlong)raw[i];
    }
    (*env)->SetLongArrayRegion(env, outStats, 0, 6, tmp);
    if ((*env)->ExceptionCheck(env)) {
        (*env)->ExceptionClear(env);
        return JNI_FALSE;
    }
    return JNI_TRUE;
}

JNIEXPORT jboolean JNICALL
Java_app_bandlimiter_TunEngine_nativeGetDirectStatsV2(JNIEnv *env, jclass clazz,
                                                      jlongArray outStats) {
    (void)clazz;
    if (outStats == NULL) {
        return JNI_FALSE;
    }
    jsize len = (*env)->GetArrayLength(env, outStats);
    if (len < 12) {
        return JNI_FALSE;
    }
    long long raw[12];
    for (int i = 0; i < 12; i++) {
        raw[i] = 0;
    }
    GetDirectStatsV2(raw);

    jlong tmp[12];
    for (int i = 0; i < 12; i++) {
        tmp[i] = (jlong)raw[i];
    }
    (*env)->SetLongArrayRegion(env, outStats, 0, 12, tmp);
    if ((*env)->ExceptionCheck(env)) {
        (*env)->ExceptionClear(env);
        return JNI_FALSE;
    }
    return JNI_TRUE;
}

JNIEXPORT jboolean JNICALL
Java_app_bandlimiter_TunEngine_nativeGetUidStats(JNIEnv *env, jclass clazz,
                                                 jint uid,
                                                 jlongArray outStats) {
    (void)clazz;
    if (outStats == NULL) {
        return JNI_FALSE;
    }
    jsize len = (*env)->GetArrayLength(env, outStats);
    if (len < 8) {
        return JNI_FALSE;
    }
    long long raw[8];
    for (int i = 0; i < 8; i++) {
        raw[i] = 0;
    }
    GetUidStats((int)uid, raw);

    jlong tmp[8];
    for (int i = 0; i < 8; i++) {
        tmp[i] = (jlong)raw[i];
    }
    (*env)->SetLongArrayRegion(env, outStats, 0, 8, tmp);
    if ((*env)->ExceptionCheck(env)) {
        (*env)->ExceptionClear(env);
        return JNI_FALSE;
    }
    return JNI_TRUE;
}
