#ifndef BANDLIMITER_UID_CALLBACK_H
#define BANDLIMITER_UID_CALLBACK_H

/*
 * Callback invoked by the Go v2 direct engine once per new TCP connection or
 * UDP session to map the original 5-tuple to an Android UID via
 * ConnectivityManager.getConnectionOwnerUid() (API 29+).
 *
 * Returns >= 0 on match, or -1 (Process.INVALID_UID) on miss / unregistered.
 */
typedef int (*bl_uid_resolver_fn)(
    int protocol,
    const unsigned char *local_ip, int local_ip_len, int local_port,
    const unsigned char *remote_ip, int remote_ip_len, int remote_port);

int bl_is_valid_fd(int fd);
int bl_dup_fd_cloexec(int fd);
void bl_close_fd(int fd);

void bl_set_uid_resolver_ptr(void *fn);
int bl_invoke_uid_resolver(
    int protocol,
    const unsigned char *local_ip, int local_ip_len, int local_port,
    const unsigned char *remote_ip, int remote_ip_len, int remote_port);

#endif /* BANDLIMITER_UID_CALLBACK_H */
