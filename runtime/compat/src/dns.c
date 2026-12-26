#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <netdb.h>
#include <netinet/in.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>

#define COMPAT_HOSTS_PATH "/etc/hosts"
#define COMPAT_SERVICES_PATH "/etc/services"
#define COMPAT_MAX_ADDRS 64
#define COMPAT_LINE_MAX 1024

typedef int (*getaddrinfo_fn)(const char *, const char *, const struct addrinfo *, struct addrinfo **);

struct compat_addr {
    int family;
    union {
        struct in_addr v4;
        struct in6_addr v6;
    } addr;
};

static int compat_parse_numeric(const char *host, struct compat_addr *out) {
    struct in_addr v4;
    struct in6_addr v6;
    if (inet_pton(AF_INET, host, &v4) == 1) {
        out->family = AF_INET;
        out->addr.v4 = v4;
        return 1;
    }
    if (inet_pton(AF_INET6, host, &v6) == 1) {
        out->family = AF_INET6;
        out->addr.v6 = v6;
        return 1;
    }
    return 0;
}

static int compat_add_hosts_matches(const char *host, struct compat_addr *addrs, size_t *count) {
    FILE *f = fopen(COMPAT_HOSTS_PATH, "r");
    if (f == NULL)
        return 0;
    char line[COMPAT_LINE_MAX];
    int found = 0;
    while (fgets(line, sizeof(line), f) != NULL) {
        char *save = NULL;
        char *addr_tok = strtok_r(line, " \t\r\n", &save);
        if (addr_tok == NULL || addr_tok[0] == '#')
            continue;
        struct compat_addr parsed;
        if (!compat_parse_numeric(addr_tok, &parsed))
            continue;
        char *name;
        while ((name = strtok_r(NULL, " \t\r\n", &save)) != NULL) {
            if (name[0] == '#')
                break;
            if (strcasecmp(name, host) == 0 && *count < COMPAT_MAX_ADDRS) {
                addrs[*count] = parsed;
                (*count)++;
                found = 1;
            }
        }
    }
    fclose(f);
    return found;
}

static void compat_add_loopback(int family, struct compat_addr *addrs, size_t *count) {
    if ((family == AF_UNSPEC || family == AF_INET) && *count < COMPAT_MAX_ADDRS) {
        struct compat_addr a;
        memset(&a, 0, sizeof(a));
        a.family = AF_INET;
        a.addr.v4.s_addr = htonl(INADDR_LOOPBACK);
        addrs[(*count)++] = a;
    }
    if ((family == AF_UNSPEC || family == AF_INET6) && *count < COMPAT_MAX_ADDRS) {
        struct compat_addr a;
        memset(&a, 0, sizeof(a));
        a.family = AF_INET6;
        a.addr.v6.s6_addr[15] = 1;
        addrs[(*count)++] = a;
    }
}

static void compat_add_wildcard(int family, struct compat_addr *addrs, size_t *count) {
    if ((family == AF_UNSPEC || family == AF_INET) && *count < COMPAT_MAX_ADDRS) {
        struct compat_addr a;
        memset(&a, 0, sizeof(a));
        a.family = AF_INET;
        a.addr.v4.s_addr = htonl(INADDR_ANY);
        addrs[(*count)++] = a;
    }
    if ((family == AF_UNSPEC || family == AF_INET6) && *count < COMPAT_MAX_ADDRS) {
        struct compat_addr a;
        memset(&a, 0, sizeof(a));
        a.family = AF_INET6;
        addrs[(*count)++] = a;
    }
}

static int compat_lookup_service_file(const char *service, const char *proto, in_port_t *port_out) {
    FILE *f = fopen(COMPAT_SERVICES_PATH, "r");
    if (f == NULL)
        return 0;
    char line[COMPAT_LINE_MAX];
    int found = 0;
    while (!found && fgets(line, sizeof(line), f) != NULL) {
        char *save = NULL;
        char *name = strtok_r(line, " \t\r\n", &save);
        if (name == NULL || name[0] == '#')
            continue;
        char *port_proto = strtok_r(NULL, " \t\r\n", &save);
        if (port_proto == NULL || port_proto[0] == '#')
            continue;
        char *slash = strchr(port_proto, '/');
        if (slash == NULL || slash[1] == '\0')
            continue;
        if (proto != NULL && strcasecmp(slash + 1, proto) != 0)
            continue;
        *slash = '\0';
        char *end = NULL;
        errno = 0;
        unsigned long port = strtoul(port_proto, &end, 10);
        if (errno != 0 || end == port_proto || *end != '\0' || port > 65535UL)
            continue;
        int match = strcasecmp(name, service) == 0;
        char *alias;
        while (!match && (alias = strtok_r(NULL, " \t\r\n", &save)) != NULL) {
            if (alias[0] == '#')
                break;
            if (strcasecmp(alias, service) == 0)
                match = 1;
        }
        if (match) {
            *port_out = htons((in_port_t)port);
            found = 1;
        }
    }
    fclose(f);
    return found;
}

static int compat_service_port(const char *service, int socktype, int flags, in_port_t *port_out) {
    if (service == NULL) {
        *port_out = 0;
        return 0;
    }
    if (service[0] == '\0')
        return EAI_NONAME;
    char *end = NULL;
    errno = 0;
    unsigned long value = strtoul(service, &end, 10);
    if (errno == 0 && end != service && *end == '\0') {
        if (value > 65535UL)
            return EAI_NONAME;
        *port_out = htons((in_port_t)value);
        return 0;
    }
    if ((flags & AI_NUMERICSERV) != 0)
        return EAI_NONAME;
    const char *proto = NULL;
    if (socktype == SOCK_STREAM)
        proto = "tcp";
    else if (socktype == SOCK_DGRAM)
        proto = "udp";
    if (compat_lookup_service_file(service, proto, port_out))
        return 0;
    return EAI_NONAME;
}

static int compat_protocol_for_socktype(int socktype) {
    if (socktype == SOCK_STREAM)
        return IPPROTO_TCP;
    if (socktype == SOCK_DGRAM)
        return IPPROTO_UDP;
    return 0;
}

static void compat_free_list(struct addrinfo *list) {
    while (list != NULL) {
        struct addrinfo *next = list->ai_next;
        if (list->ai_canonname != NULL)
            free(list->ai_canonname);
        if (list->ai_addr != NULL)
            free(list->ai_addr);
        free(list);
        list = next;
    }
}

static struct addrinfo *compat_make_node(const struct compat_addr *addr, in_port_t port, int socktype, int protocol,
                                         const char *canonname) {
    struct addrinfo *ai = calloc(1, sizeof(*ai));
    if (ai == NULL)
        return NULL;
    if (addr->family == AF_INET) {
        struct sockaddr_in *sin = calloc(1, sizeof(*sin));
        if (sin == NULL) {
            free(ai);
            return NULL;
        }
        sin->sin_len = sizeof(*sin);
        sin->sin_family = AF_INET;
        sin->sin_port = port;
        sin->sin_addr = addr->addr.v4;
        ai->ai_addr = (struct sockaddr *)sin;
        ai->ai_addrlen = sizeof(*sin);
    } else {
        struct sockaddr_in6 *sin6 = calloc(1, sizeof(*sin6));
        if (sin6 == NULL) {
            free(ai);
            return NULL;
        }
        sin6->sin6_len = sizeof(*sin6);
        sin6->sin6_family = AF_INET6;
        sin6->sin6_port = port;
        sin6->sin6_flowinfo = 0;
        sin6->sin6_addr = addr->addr.v6;
        sin6->sin6_scope_id = 0;
        ai->ai_addr = (struct sockaddr *)sin6;
        ai->ai_addrlen = sizeof(*sin6);
    }
    ai->ai_family = addr->family;
    ai->ai_socktype = socktype;
    ai->ai_protocol = protocol;
    ai->ai_flags = 0;
    if (canonname != NULL) {
        ai->ai_canonname = strdup(canonname);
        if (ai->ai_canonname == NULL) {
            free(ai->ai_addr);
            free(ai);
            return NULL;
        }
    }
    return ai;
}

static int compat_build_results(const struct compat_addr *addrs, size_t count, int family, int socktype,
                                int protocol, int flags, const char *canonname, struct addrinfo **res) {
    int types[2];
    int type_count = 0;
    if (socktype == SOCK_STREAM || socktype == SOCK_DGRAM) {
        types[type_count++] = socktype;
    } else {
        types[type_count++] = SOCK_DGRAM;
        types[type_count++] = SOCK_STREAM;
    }
    struct addrinfo *head = NULL;
    struct addrinfo *tail = NULL;
    for (size_t i = 0; i < count; i++) {
        if (family != AF_UNSPEC && addrs[i].family != family)
            continue;
        for (int t = 0; t < type_count; t++) {
            int proto = protocol != 0 ? protocol : compat_protocol_for_socktype(types[t]);
            const char *canon = (head == NULL && (flags & AI_CANONNAME) != 0) ? canonname : NULL;
            struct addrinfo *node = compat_make_node(&addrs[i], 0, types[t], proto, canon);
            if (node == NULL) {
                compat_free_list(head);
                return EAI_MEMORY;
            }
            if (head == NULL)
                head = node;
            else
                tail->ai_next = node;
            tail = node;
        }
    }
    if (head == NULL)
        return EAI_NONAME;
    *res = head;
    return 0;
}

static int compat_is_localhost(const char *host) {
    size_t len = strlen(host);
    if (len > 0 && host[len - 1] == '.')
        len--;
    return len == 9 && strncasecmp(host, "localhost", 9) == 0;
}

int getaddrinfo(const char *node, const char *service, const struct addrinfo *hints, struct addrinfo **res) {
    if (res == NULL)
        return EAI_FAIL;
    *res = NULL;
    if (node == NULL && service == NULL)
        return EAI_NONAME;
    int family = AF_UNSPEC;
    int socktype = 0;
    int protocol = 0;
    int flags = 0;
    if (hints != NULL) {
        family = hints->ai_family;
        if (family == 0)
            family = AF_UNSPEC;
        if (family != AF_UNSPEC && family != AF_INET && family != AF_INET6)
            return EAI_FAMILY;
        socktype = hints->ai_socktype;
        if (socktype != 0 && socktype != SOCK_STREAM && socktype != SOCK_DGRAM && socktype != SOCK_RAW)
            return EAI_SOCKTYPE;
        protocol = hints->ai_protocol;
        flags = hints->ai_flags;
    }

    struct compat_addr addrs[COMPAT_MAX_ADDRS];
    size_t count = 0;
    if (node == NULL) {
        if ((flags & AI_PASSIVE) != 0)
            compat_add_wildcard(family, addrs, &count);
        else
            compat_add_loopback(family, addrs, &count);
    } else {
        struct compat_addr parsed;
        if (compat_parse_numeric(node, &parsed)) {
            if (family != AF_UNSPEC && parsed.family != family)
                return EAI_NONAME;
            addrs[count++] = parsed;
        } else if ((flags & AI_NUMERICHOST) != 0) {
            return EAI_NONAME;
        } else {
            compat_add_hosts_matches(node, addrs, &count);
            if (count == 0 && compat_is_localhost(node))
                compat_add_loopback(AF_UNSPEC, addrs, &count);
            if (count == 0) {
                getaddrinfo_fn real = (getaddrinfo_fn)dlsym(RTLD_NEXT, "getaddrinfo");
                if (real == NULL)
                    return EAI_FAIL;
                return real(node, service, hints, res);
            }
        }
    }

    in_port_t port = 0;
    int srv = compat_service_port(service, socktype, flags, &port);
    if (srv != 0)
        return srv;

    struct addrinfo *list = NULL;
    int rc = compat_build_results(addrs, count, family, socktype, protocol, flags, node, &list);
    if (rc != 0)
        return rc;
    for (struct addrinfo *ai = list; ai != NULL; ai = ai->ai_next) {
        if (ai->ai_family == AF_INET)
            ((struct sockaddr_in *)ai->ai_addr)->sin_port = port;
        else
            ((struct sockaddr_in6 *)ai->ai_addr)->sin6_port = port;
    }
    *res = list;
    return 0;
}
