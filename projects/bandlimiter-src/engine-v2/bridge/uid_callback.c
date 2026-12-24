#include "uid_callback.h"

#include <fcntl.h>
#include <pthread.h>
#include <stddef.h>
#include <unistd.h>

static pthread_mutex_t g_resolver_mu = PTHREAD_MUTEX_INITIALIZER;
static bl_uid_resolver_fn g_uid_resolver = NULL;

int bl_is_valid_fd(int fd) {
    if (fd < 0) {
        return 0;
    }
    return fcntl(fd, F_GETFD) != -1 ? 1 : 0;
}

int bl_dup_fd_cloexec(int fd) {
    if (fd < 0) {
        return -1;
    }
    return fcntl(fd, F_DUPFD_CLOEXEC, 0);
}

void bl_close_fd(int fd) {
    if (fd >= 0) {
        (void)close(fd);
    }
}

void bl_set_uid_resolver_ptr(void *fn) {
    pthread_mutex_lock(&g_resolver_mu);
    g_uid_resolver = (bl_uid_resolver_fn)fn;
    pthread_mutex_unlock(&g_resolver_mu);
}

int bl_invoke_uid_resolver(
    int protocol,
    const unsigned char *local_ip, int local_ip_len, int local_port,
    const unsigned char *remote_ip, int remote_ip_len, int remote_port) {
    pthread_mutex_lock(&g_resolver_mu);
    bl_uid_resolver_fn fn = g_uid_resolver;
    pthread_mutex_unlock(&g_resolver_mu);

    if (fn == NULL) {
        return -1;
    }
    return fn(protocol, local_ip, local_ip_len, local_port,
              remote_ip, remote_ip_len, remote_port);
}
