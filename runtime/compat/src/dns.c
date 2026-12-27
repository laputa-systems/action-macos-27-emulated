#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

#define COMPAT_HOSTS_PATH "/etc/hosts"
#define COMPAT_SERVICES_PATH "/etc/services"
#define COMPAT_RESOLV_PATH "/etc/resolv.conf"
#define COMPAT_MAX_ADDRS 64
#define COMPAT_LINE_MAX 1024
#define COMPAT_MAX_NS 3
#define COMPAT_MAX_SEARCH 6
#define COMPAT_DNS_NAME_MAX 256
#define COMPAT_DNS_MSG_MAX 4096
#define COMPAT_DNS_PORT 53

struct compat_addr {
    int family;
    union {
        struct in_addr v4;
        struct in6_addr v6;
    } addr;
};

struct compat_dns_server {
    int family;
    union {
        struct in_addr v4;
        struct in6_addr v6;
    } addr;
};

struct compat_resolv {
    struct compat_dns_server servers[COMPAT_MAX_NS];
    size_t server_count;
    char search[COMPAT_MAX_SEARCH][COMPAT_DNS_NAME_MAX];
    size_t search_count;
    int timeout;
    int attempts;
    int ndots;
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

static void compat_resolv_defaults(struct compat_resolv *cfg) {
    memset(cfg, 0, sizeof(*cfg));
    cfg->timeout = 5;
    cfg->attempts = 2;
    cfg->ndots = 1;
}

static void compat_resolv_add_search(struct compat_resolv *cfg, const char *domain) {
    size_t len = strlen(domain);
    if (len > 0 && domain[len - 1] == '.')
        len--;
    if (len == 0 || len >= COMPAT_DNS_NAME_MAX)
        return;
    if (cfg->search_count >= COMPAT_MAX_SEARCH)
        return;
    for (size_t i = 0; i < cfg->search_count; i++) {
        if (strlen(cfg->search[i]) == len && strncasecmp(cfg->search[i], domain, len) == 0)
            return;
    }
    memcpy(cfg->search[cfg->search_count], domain, len);
    cfg->search[cfg->search_count][len] = '\0';
    cfg->search_count++;
}

static void compat_resolv_parse_option(struct compat_resolv *cfg, const char *option) {
    const char *colon = strchr(option, ':');
    if (colon == NULL)
        return;
    char *end = NULL;
    errno = 0;
    long value = strtol(colon + 1, &end, 10);
    if (errno != 0 || end == colon + 1 || *end != '\0')
        return;
    size_t key_len = (size_t)(colon - option);
    if (key_len == 7 && strncmp(option, "timeout", 7) == 0) {
        if (value >= 1 && value <= 30)
            cfg->timeout = (int)value;
    } else if (key_len == 8 && strncmp(option, "attempts", 8) == 0) {
        if (value >= 1 && value <= 5)
            cfg->attempts = (int)value;
    } else if (key_len == 5 && strncmp(option, "ndots", 5) == 0) {
        if (value >= 0 && value <= 15)
            cfg->ndots = (int)value;
    }
}

static void compat_resolv_parse(struct compat_resolv *cfg) {
    compat_resolv_defaults(cfg);
    FILE *f = fopen(COMPAT_RESOLV_PATH, "r");
    if (f == NULL)
        return;
    char line[COMPAT_LINE_MAX];
    while (fgets(line, sizeof(line), f) != NULL) {
        char *comment = strpbrk(line, "#;");
        if (comment != NULL)
            *comment = '\0';
        char *save = NULL;
        char *keyword = strtok_r(line, " \t\r\n", &save);
        if (keyword == NULL)
            continue;
        if (strcmp(keyword, "nameserver") == 0) {
            char *server = strtok_r(NULL, " \t\r\n", &save);
            if (server == NULL || cfg->server_count >= COMPAT_MAX_NS)
                continue;
            struct compat_dns_server parsed;
            memset(&parsed, 0, sizeof(parsed));
            if (inet_pton(AF_INET, server, &parsed.addr.v4) == 1)
                parsed.family = AF_INET;
            else if (inet_pton(AF_INET6, server, &parsed.addr.v6) == 1)
                parsed.family = AF_INET6;
            else
                continue;
            cfg->servers[cfg->server_count++] = parsed;
        } else if (strcmp(keyword, "domain") == 0) {
            char *domain = strtok_r(NULL, " \t\r\n", &save);
            cfg->search_count = 0;
            if (domain != NULL)
                compat_resolv_add_search(cfg, domain);
        } else if (strcmp(keyword, "search") == 0) {
            cfg->search_count = 0;
            char *domain;
            while ((domain = strtok_r(NULL, " \t\r\n", &save)) != NULL)
                compat_resolv_add_search(cfg, domain);
        } else if (strcmp(keyword, "options") == 0) {
            char *option;
            while ((option = strtok_r(NULL, " \t\r\n", &save)) != NULL)
                compat_resolv_parse_option(cfg, option);
        }
    }
    fclose(f);
}

static uint16_t compat_dns_u16(const unsigned char *data) {
    return (uint16_t)(((uint16_t)data[0] << 8) | (uint16_t)data[1]);
}

static uint16_t compat_dns_next_id(void) {
    static unsigned long counter;
    struct timeval tv;
    gettimeofday(&tv, NULL);
    unsigned long value = (unsigned long)getpid() * 2654435761UL;
    value ^= (unsigned long)tv.tv_sec;
    value ^= (unsigned long)tv.tv_usec << 7;
    value ^= __atomic_fetch_add(&counter, 1UL, __ATOMIC_RELAXED);
    return (uint16_t)((value ^ (value >> 16)) & 0xFFFF);
}

static long compat_now_ms(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (long)tv.tv_sec * 1000L + (long)(tv.tv_usec / 1000L);
}

static int compat_dns_encode_name(const char *name, unsigned char *out, size_t cap, size_t *pos) {
    size_t len = strlen(name);
    if (len > 0 && name[len - 1] == '.')
        len--;
    if (len == 0 || len > 253)
        return 0;
    size_t offset = 0;
    while (offset < len) {
        size_t label = 0;
        while (offset + label < len && name[offset + label] != '.')
            label++;
        if (label == 0 || label > 63)
            return 0;
        if (*pos + 1 + label + 1 > cap)
            return 0;
        out[(*pos)++] = (unsigned char)label;
        memcpy(out + *pos, name + offset, label);
        *pos += label;
        offset += label;
        if (offset < len && name[offset] == '.')
            offset++;
        if (offset < len && name[offset] == '.')
            return 0;
    }
    if (*pos + 1 > cap)
        return 0;
    out[(*pos)++] = 0;
    return 1;
}

static size_t compat_dns_build_query(uint16_t id, const char *name, uint16_t qtype, unsigned char *buf, size_t cap) {
    if (cap < 16)
        return 0;
    memset(buf, 0, 12);
    buf[0] = (unsigned char)(id >> 8);
    buf[1] = (unsigned char)(id & 0xFF);
    buf[2] = 0x01;
    buf[3] = 0x00;
    buf[4] = 0x00;
    buf[5] = 0x01;
    size_t pos = 12;
    if (!compat_dns_encode_name(name, buf, cap, &pos))
        return 0;
    if (pos + 4 > cap)
        return 0;
    buf[pos++] = (unsigned char)(qtype >> 8);
    buf[pos++] = (unsigned char)(qtype & 0xFF);
    buf[pos++] = 0x00;
    buf[pos++] = 0x01;
    return pos;
}

static int compat_dns_read_name(const unsigned char *msg, size_t len, size_t *pos_inout, char *out, size_t outcap) {
    size_t pos = *pos_inout;
    size_t end = 0;
    int jumped = 0;
    int jumps = 0;
    size_t outpos = 0;
    while (1) {
        if (pos >= len)
            return 0;
        unsigned char label = msg[pos];
        if (label == 0) {
            if (!jumped)
                end = pos + 1;
            break;
        }
        if ((label & 0xC0) == 0xC0) {
            if (pos + 1 >= len)
                return 0;
            if (++jumps > 16)
                return 0;
            uint16_t target = (uint16_t)(((uint16_t)(label & 0x3F) << 8) | (uint16_t)msg[pos + 1]);
            if (!jumped)
                end = pos + 2;
            jumped = 1;
            if (target >= len)
                return 0;
            pos = target;
            continue;
        }
        if ((label & 0xC0) != 0)
            return 0;
        if (pos + 1 + label > len)
            return 0;
        if (out != NULL) {
            if (outpos + 1 + label + 1 > outcap)
                return 0;
            if (outpos > 0)
                out[outpos++] = '.';
            for (size_t i = 0; i < label; i++) {
                unsigned char c = msg[pos + 1 + i];
                if (c >= 'A' && c <= 'Z')
                    c = (unsigned char)(c + ('a' - 'A'));
                out[outpos++] = (char)c;
            }
        }
        pos += 1 + label;
    }
    if (out != NULL) {
        if (outpos + 1 > outcap)
            return 0;
        out[outpos] = '\0';
    }
    *pos_inout = end;
    return 1;
}

static void compat_dns_add_addr(struct compat_addr *addrs, size_t *count, size_t max_addrs, int family,
                                const unsigned char *data, size_t rdlen) {
    if (*count >= max_addrs)
        return;
    struct compat_addr candidate;
    memset(&candidate, 0, sizeof(candidate));
    if (family == AF_INET) {
        if (rdlen != 4)
            return;
        candidate.family = AF_INET;
        memcpy(&candidate.addr.v4, data, 4);
    } else {
        if (rdlen != 16)
            return;
        candidate.family = AF_INET6;
        memcpy(&candidate.addr.v6, data, 16);
    }
    for (size_t i = 0; i < *count; i++) {
        if (addrs[i].family != family)
            continue;
        if (family == AF_INET && memcmp(&addrs[i].addr.v4, &candidate.addr.v4, 4) == 0)
            return;
        if (family == AF_INET6 && memcmp(&addrs[i].addr.v6, &candidate.addr.v6, 16) == 0)
            return;
    }
    addrs[(*count)++] = candidate;
}

static int compat_dns_parse_response(const unsigned char *msg, size_t len, uint16_t id, const char *qname,
                                     uint16_t qtype, int family, struct compat_addr *addrs, size_t *count,
                                     size_t max_addrs, int *rcode_out, int *truncated_out) {
    if (len < 12)
        return 0;
    if (compat_dns_u16(msg) != id)
        return 0;
    uint16_t flags = compat_dns_u16(msg + 2);
    if ((flags & 0x8000) == 0)
        return 0;
    if (((flags >> 11) & 0xF) != 0)
        return 0;
    *rcode_out = flags & 0xF;
    *truncated_out = (flags & 0x0200) != 0 ? 1 : 0;
    if (*truncated_out)
        return 1;
    if (*rcode_out != 0)
        return 1;
    uint16_t qdcount = compat_dns_u16(msg + 4);
    uint16_t ancount = compat_dns_u16(msg + 6);
    if (qdcount != 1)
        return 0;
    size_t pos = 12;
    char namebuf[COMPAT_DNS_NAME_MAX];
    if (!compat_dns_read_name(msg, len, &pos, namebuf, sizeof(namebuf)))
        return 0;
    if (strcasecmp(namebuf, qname) != 0)
        return 0;
    if (pos + 4 > len)
        return 0;
    if (compat_dns_u16(msg + pos) != qtype || compat_dns_u16(msg + pos + 2) != 1)
        return 0;
    pos += 4;
    for (uint16_t i = 0; i < ancount; i++) {
        if (!compat_dns_read_name(msg, len, &pos, NULL, 0))
            return 0;
        if (pos + 10 > len)
            return 0;
        uint16_t rr_type = compat_dns_u16(msg + pos);
        uint16_t rr_class = compat_dns_u16(msg + pos + 2);
        uint16_t rdlen = compat_dns_u16(msg + pos + 8);
        pos += 10;
        if (pos + rdlen > len)
            return 0;
        if (rr_class == 1 && (rr_type == 1 || rr_type == 28)) {
            int rr_family = rr_type == 1 ? AF_INET : AF_INET6;
            if (family == AF_UNSPEC || family == rr_family)
                compat_dns_add_addr(addrs, count, max_addrs, rr_family, msg + pos, rdlen);
        }
        pos += rdlen;
    }
    return 1;
}

static int compat_dns_wait(int fd, short events, long deadline) {
    while (1) {
        long now = compat_now_ms();
        if (deadline <= now)
            return 0;
        struct pollfd pfd;
        pfd.fd = fd;
        pfd.events = events;
        pfd.revents = 0;
        long remaining = deadline - now;
        int timeout = remaining > 30000L ? 30000 : (int)remaining;
        int rc = poll(&pfd, 1, timeout);
        if (rc > 0)
            return 1;
        if (rc == 0)
            return 0;
        if (errno != EINTR)
            return 0;
    }
}

static int compat_dns_write_all(int fd, const unsigned char *data, size_t len, long deadline) {
    size_t offset = 0;
    while (offset < len) {
        if (!compat_dns_wait(fd, POLLOUT, deadline))
            return 0;
        ssize_t n = send(fd, data + offset, len - offset, 0);
        if (n < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)
                continue;
            return 0;
        }
        if (n == 0)
            return 0;
        offset += (size_t)n;
    }
    return 1;
}

static int compat_dns_read_all(int fd, unsigned char *data, size_t len, long deadline) {
    size_t offset = 0;
    while (offset < len) {
        if (!compat_dns_wait(fd, POLLIN, deadline))
            return 0;
        ssize_t n = recv(fd, data + offset, len - offset, 0);
        if (n < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)
                continue;
            return 0;
        }
        if (n == 0)
            return 0;
        offset += (size_t)n;
    }
    return 1;
}

static socklen_t compat_dns_server_addr(const struct compat_dns_server *server, struct sockaddr_storage *storage) {
    memset(storage, 0, sizeof(*storage));
    if (server->family == AF_INET) {
        struct sockaddr_in *sin = (struct sockaddr_in *)storage;
        sin->sin_len = sizeof(*sin);
        sin->sin_family = AF_INET;
        sin->sin_port = htons(COMPAT_DNS_PORT);
        sin->sin_addr = server->addr.v4;
        return sizeof(*sin);
    }
    struct sockaddr_in6 *sin6 = (struct sockaddr_in6 *)storage;
    sin6->sin6_len = sizeof(*sin6);
    sin6->sin6_family = AF_INET6;
    sin6->sin6_port = htons(COMPAT_DNS_PORT);
    sin6->sin6_addr = server->addr.v6;
    return sizeof(*sin6);
}

static int compat_dns_query_udp(const struct compat_dns_server *server, const unsigned char *query, size_t qlen,
                                uint16_t id, const char *qname, uint16_t qtype, int family,
                                struct compat_addr *addrs, size_t *count, size_t max_addrs, int *rcode,
                                int *truncated, int timeout_ms) {
    int fd = socket(server->family, SOCK_DGRAM, 0);
    if (fd < 0)
        return 0;
    struct sockaddr_storage storage;
    socklen_t addrlen = compat_dns_server_addr(server, &storage);
    if (connect(fd, (struct sockaddr *)&storage, addrlen) != 0) {
        close(fd);
        return 0;
    }
    struct timeval tv;
    tv.tv_sec = timeout_ms / 1000;
    tv.tv_usec = (timeout_ms % 1000) * 1000;
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    if (send(fd, query, qlen, 0) != (ssize_t)qlen) {
        close(fd);
        return 0;
    }
    long deadline = compat_now_ms() + timeout_ms;
    unsigned char response[COMPAT_DNS_MSG_MAX];
    ssize_t got = -1;
    while (1) {
        if (!compat_dns_wait(fd, POLLIN, deadline))
            break;
        got = recv(fd, response, sizeof(response), 0);
        if (got < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)
                continue;
            break;
        }
        break;
    }
    close(fd);
    if (got <= 0)
        return 0;
    *rcode = -1;
    *truncated = 0;
    if (!compat_dns_parse_response(response, (size_t)got, id, qname, qtype, family, addrs, count, max_addrs, rcode,
                                   truncated))
        return 0;
    return 1;
}

static int compat_dns_query_tcp(const struct compat_dns_server *server, const unsigned char *query, size_t qlen,
                                uint16_t id, const char *qname, uint16_t qtype, int family,
                                struct compat_addr *addrs, size_t *count, size_t max_addrs, int *rcode,
                                int timeout_ms) {
    int fd = socket(server->family, SOCK_STREAM, 0);
    if (fd < 0)
        return 0;
    int fl = fcntl(fd, F_GETFL, 0);
    if (fl < 0 || fcntl(fd, F_SETFL, fl | O_NONBLOCK) < 0) {
        close(fd);
        return 0;
    }
    struct sockaddr_storage storage;
    socklen_t addrlen = compat_dns_server_addr(server, &storage);
    long deadline = compat_now_ms() + timeout_ms;
    int rc = connect(fd, (struct sockaddr *)&storage, addrlen);
    if (rc != 0) {
        if (errno != EINPROGRESS) {
            close(fd);
            return 0;
        }
        if (!compat_dns_wait(fd, POLLOUT, deadline)) {
            close(fd);
            return 0;
        }
        int so_error = 0;
        socklen_t optlen = sizeof(so_error);
        if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &so_error, &optlen) != 0 || so_error != 0) {
            close(fd);
            return 0;
        }
    }
    if (qlen > COMPAT_DNS_MSG_MAX) {
        close(fd);
        return 0;
    }
    unsigned char packet[2 + COMPAT_DNS_MSG_MAX];
    packet[0] = (unsigned char)(qlen >> 8);
    packet[1] = (unsigned char)(qlen & 0xFF);
    memcpy(packet + 2, query, qlen);
    if (!compat_dns_write_all(fd, packet, qlen + 2, deadline)) {
        close(fd);
        return 0;
    }
    unsigned char lengthbuf[2];
    if (!compat_dns_read_all(fd, lengthbuf, 2, deadline)) {
        close(fd);
        return 0;
    }
    size_t response_len = compat_dns_u16(lengthbuf);
    if (response_len < 12 || response_len > COMPAT_DNS_MSG_MAX) {
        close(fd);
        return 0;
    }
    unsigned char response[COMPAT_DNS_MSG_MAX];
    if (!compat_dns_read_all(fd, response, response_len, deadline)) {
        close(fd);
        return 0;
    }
    close(fd);
    *rcode = -1;
    int truncated = 0;
    if (!compat_dns_parse_response(response, response_len, id, qname, qtype, family, addrs, count, max_addrs, rcode,
                                   &truncated))
        return 0;
    return 1;
}

static int compat_dns_query_server(const struct compat_dns_server *server, uint16_t id, const char *qname,
                                   uint16_t qtype, int family, struct compat_addr *addrs, size_t *count,
                                   size_t max_addrs, int *rcode_out, int timeout_ms) {
    unsigned char query[COMPAT_DNS_NAME_MAX + 16];
    size_t qlen = compat_dns_build_query(id, qname, qtype, query, sizeof(query));
    if (qlen == 0)
        return 0;
    int rcode = -1;
    int truncated = 0;
    if (!compat_dns_query_udp(server, query, qlen, id, qname, qtype, family, addrs, count, max_addrs, &rcode,
                              &truncated, timeout_ms))
        return 0;
    if (truncated) {
        if (!compat_dns_query_tcp(server, query, qlen, id, qname, qtype, family, addrs, count, max_addrs, &rcode,
                                  timeout_ms))
            return 0;
    }
    *rcode_out = rcode;
    return 1;
}

static int compat_dns_resolve_name(const struct compat_resolv *cfg, const char *qname, int family,
                                   struct compat_addr *addrs, size_t *count, size_t max_addrs, int *temporary) {
    uint16_t qtypes[2];
    int type_count = 0;
    if (family == AF_UNSPEC || family == AF_INET)
        qtypes[type_count++] = 1;
    if (family == AF_UNSPEC || family == AF_INET6)
        qtypes[type_count++] = 28;
    int saw_temp = 0;
    int nxdomain = 0;
    for (int t = 0; t < type_count && !nxdomain; t++) {
        uint16_t qtype = qtypes[t];
        int query_family = qtype == 1 ? AF_INET : AF_INET6;
        int done = 0;
        for (int attempt = 0; attempt < cfg->attempts && !done; attempt++) {
            for (size_t s = 0; s < cfg->server_count && !done; s++) {
                size_t index = (s + (size_t)attempt) % cfg->server_count;
                uint16_t id = compat_dns_next_id();
                int rcode = -1;
                if (compat_dns_query_server(&cfg->servers[index], id, qname, qtype, query_family, addrs, count,
                                            max_addrs, &rcode, cfg->timeout * 1000)) {
                    if (rcode == 0) {
                        done = 1;
                    } else if (rcode == 3) {
                        nxdomain = 1;
                        done = 1;
                    } else {
                        saw_temp = 1;
                    }
                } else {
                    saw_temp = 1;
                }
            }
        }
    }
    if (*count > 0)
        return 0;
    if (nxdomain)
        return 1;
    if (saw_temp)
        *temporary = 1;
    return 1;
}

static int compat_dns_lookup(const char *node, int family, struct compat_addr *addrs, size_t *count,
                             size_t max_addrs) {
    struct compat_resolv cfg;
    compat_resolv_parse(&cfg);
    if (cfg.server_count == 0)
        return EAI_AGAIN;
    size_t node_len = strlen(node);
    if (node_len == 0 || node_len >= COMPAT_DNS_NAME_MAX)
        return EAI_NONAME;
    char base[COMPAT_DNS_NAME_MAX];
    memcpy(base, node, node_len + 1);
    int trailing_dot = base[node_len - 1] == '.';
    if (trailing_dot) {
        base[node_len - 1] = '\0';
        if (base[0] == '\0')
            return EAI_NONAME;
    }
    int dots = 0;
    for (size_t i = 0; base[i] != '\0'; i++) {
        if (base[i] == '.')
            dots++;
    }
    char candidates[COMPAT_MAX_SEARCH + 2][COMPAT_DNS_NAME_MAX];
    size_t candidate_count = 0;
    if (trailing_dot) {
        memcpy(candidates[candidate_count++], base, strlen(base) + 1);
    } else {
        int search_first = cfg.search_count > 0 && dots < cfg.ndots;
        if (!search_first)
            memcpy(candidates[candidate_count++], base, strlen(base) + 1);
        size_t base_len = strlen(base);
        for (size_t i = 0; i < cfg.search_count; i++) {
            size_t search_len = strlen(cfg.search[i]);
            if (base_len + 1 + search_len >= COMPAT_DNS_NAME_MAX)
                continue;
            if (candidate_count >= COMPAT_MAX_SEARCH + 1)
                break;
            char *target = candidates[candidate_count++];
            memcpy(target, base, base_len);
            target[base_len] = '.';
            memcpy(target + base_len + 1, cfg.search[i], search_len + 1);
        }
        if (search_first && candidate_count < COMPAT_MAX_SEARCH + 2)
            memcpy(candidates[candidate_count++], base, strlen(base) + 1);
    }
    int saw_temp = 0;
    for (size_t i = 0; i < candidate_count; i++) {
        struct compat_addr scratch[COMPAT_MAX_ADDRS];
        size_t scratch_count = 0;
        int temporary = 0;
        if (compat_dns_resolve_name(&cfg, candidates[i], family, scratch, &scratch_count, COMPAT_MAX_ADDRS,
                                    &temporary) == 0 &&
            scratch_count > 0) {
            for (size_t j = 0; j < scratch_count && *count < max_addrs; j++)
                addrs[(*count)++] = scratch[j];
            return 0;
        }
        if (temporary)
            saw_temp = 1;
    }
    return saw_temp ? EAI_AGAIN : EAI_NONAME;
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
                int rc = compat_dns_lookup(node, family, addrs, &count, COMPAT_MAX_ADDRS);
                if (rc != 0)
                    return rc;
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
