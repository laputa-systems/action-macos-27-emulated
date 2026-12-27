#include <dlfcn.h>
#include <errno.h>
#include <net/if.h>
#include <stdint.h>
#include <string.h>
#include <sys/socket.h>
#include <unistd.h>

/* Darwin and Linux name the same interfaces differently: macOS loopback is
   lo0 while Linux calls it lo. Darling's if_nametoindex resolves the Darwin
   name against the Linux host table, so lo0 reports ENXIO ("Device not
   configured") unless the compat layer maps it first. */
#define COMPAT_DARWIN_LOOPBACK "lo0"
#define COMPAT_LINUX_LOOPBACK "lo"

#define COMPAT_IPPROTO_IP 0
#define COMPAT_IPPROTO_IPV6 41
#define COMPAT_IP_BOUND_IF 25
#define COMPAT_IPV6_BOUND_IF 125

#define COMPAT_LINUX_NR_SETSOCKOPT 208
#define COMPAT_LINUX_SOL_SOCKET 1
#define COMPAT_LINUX_SO_BINDTODEVICE 25
#define COMPAT_LINUX_IPPROTO_IP 0
#define COMPAT_LINUX_IPPROTO_IPV6 41
#define COMPAT_LINUX_IP_UNICAST_IF 50
#define COMPAT_LINUX_IPV6_UNICAST_IF 76

typedef unsigned int (*compat_nametoindex_fn)(const char *);
typedef char *(*compat_indextoname_fn)(unsigned int, char *);
typedef int (*compat_setsockopt_fn)(int, int, int, const void *, socklen_t);

static compat_nametoindex_fn compat_real_nametoindex(void) {
    static compat_nametoindex_fn fn;
    if (fn == NULL)
        fn = (compat_nametoindex_fn)dlsym(RTLD_NEXT, "if_nametoindex");
    return fn;
}

static compat_indextoname_fn compat_real_indextoname(void) {
    static compat_indextoname_fn fn;
    if (fn == NULL)
        fn = (compat_indextoname_fn)dlsym(RTLD_NEXT, "if_indextoname");
    return fn;
}

static compat_setsockopt_fn compat_real_setsockopt(void) {
    static compat_setsockopt_fn fn;
    if (fn == NULL)
        fn = (compat_setsockopt_fn)dlsym(RTLD_NEXT, "setsockopt");
    return fn;
}

unsigned int if_nametoindex(const char *name) {
    compat_nametoindex_fn real = compat_real_nametoindex();
    const char *lookup = name;
    if (name != NULL && strcmp(name, COMPAT_DARWIN_LOOPBACK) == 0)
        lookup = COMPAT_LINUX_LOOPBACK;
    if (real == NULL) {
        errno = ENOSYS;
        return 0;
    }
    unsigned int index = real(lookup);
    if (index == 0 && (errno == ENODEV || errno == 0))
        errno = ENXIO;
    return index;
}

/* Darling rejects Darwin's IP_BOUND_IF/IPV6_BOUND_IF with EOPNOTSUPP and has
   no unprivileged Darwin spelling that reaches the Linux host socket option.
   Apply the restriction on the real host descriptor with the Linux socket
   option that binds the interface: SO_BINDTODEVICE (send and receive) or,
   when the kernel reserves that option for privileged callers, IP_UNICAST_IF
   with the interface index. The descriptor numbering in a Darling guest is
   the host's, so the raw aarch64 setsockopt targets the same socket. */
static long compat_raw_setsockopt(int fd, int level, int option, const void *value,
                                  unsigned int length) {
    register long x8 __asm__("x8") = COMPAT_LINUX_NR_SETSOCKOPT;
    register long x0 __asm__("x0") = fd;
    register long x1 __asm__("x1") = level;
    register long x2 __asm__("x2") = option;
    register long x3 __asm__("x3") = (long)value;
    register long x4 __asm__("x4") = length;
    __asm__ volatile("svc #0"
                     : "+r"(x0)
                     : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x8)
                     : "memory", "cc");
    return x0;
}

static int compat_bound_interface(int fd, unsigned int index, int ipv6) {
    compat_indextoname_fn indextoname = compat_real_indextoname();
    if (indextoname == NULL) {
        errno = ENOSYS;
        return -1;
    }
    if (index == 0) {
        errno = ENXIO;
        return -1;
    }
    char name[IFNAMSIZ];
    if (indextoname(index, name) == NULL) {
        errno = ENXIO;
        return -1;
    }
    char padded[IFNAMSIZ];
    memset(padded, 0, sizeof padded);
    strncpy(padded, name, sizeof padded - 1);
    long applied = compat_raw_setsockopt(fd, COMPAT_LINUX_SOL_SOCKET, COMPAT_LINUX_SO_BINDTODEVICE,
                                         padded, sizeof padded);
    if (applied == 0)
        return 0;
    if (applied != -EPERM && applied != -EACCES && applied != -ENOPROTOOPT)
        goto failed;
    uint32_t network = htonl(index);
    uint32_t host = index;
    if (ipv6) {
        applied = compat_raw_setsockopt(fd, COMPAT_LINUX_IPPROTO_IPV6, COMPAT_LINUX_IPV6_UNICAST_IF,
                                        &host, sizeof host);
    } else {
        applied = compat_raw_setsockopt(fd, COMPAT_LINUX_IPPROTO_IP, COMPAT_LINUX_IP_UNICAST_IF,
                                        &network, sizeof network);
        if (applied == -EINVAL)
            applied = compat_raw_setsockopt(fd, COMPAT_LINUX_IPPROTO_IP, COMPAT_LINUX_IP_UNICAST_IF,
                                            &host, sizeof host);
    }
    if (applied == 0)
        return 0;
failed:
    switch ((int)-applied) {
    case EPERM:
    case EACCES:
        errno = EACCES;
        break;
    case ENODEV:
        errno = ENXIO;
        break;
    case EINVAL:
        errno = EINVAL;
        break;
    default:
        errno = EOPNOTSUPP;
        break;
    }
    return -1;
}

int setsockopt(int fd, int level, int option, const void *value, socklen_t length) {
    if ((level == COMPAT_IPPROTO_IP && option == COMPAT_IP_BOUND_IF) ||
        (level == COMPAT_IPPROTO_IPV6 && option == COMPAT_IPV6_BOUND_IF)) {
        if (value == NULL || length < sizeof(uint32_t)) {
            errno = EINVAL;
            return -1;
        }
        uint32_t index;
        memcpy(&index, value, sizeof index);
        return compat_bound_interface(fd, index, level == COMPAT_IPPROTO_IPV6);
    }
    compat_setsockopt_fn real = compat_real_setsockopt();
    if (real == NULL) {
        errno = ENOSYS;
        return -1;
    }
    return real(fd, level, option, value, length);
}
