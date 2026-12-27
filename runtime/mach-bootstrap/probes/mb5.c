#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <bsm/audit.h>
#include <bsm/libbsm.h>
#include <mach/mach.h>

extern mach_port_t audit_session_self(void);
extern int getaudit_addr(auditinfo_addr_t *, int);

int main(void) {
    auditinfo_addr_t auinfo;
    memset(&auinfo, 0, sizeof(auinfo));
    auinfo.ai_termid.at_type = AU_IPv4;
    auinfo.ai_auid = getuid();
    auinfo.ai_asid = AU_ASSIGN_ASID;
    errno = 0;
    int r = setaudit_addr(&auinfo, sizeof(auinfo));
    printf("sizeof(auinfo)=%zu setaudit_addr r=%d errno=%d (%s) asid=%u\n", sizeof(auinfo), r, errno,
           strerror(errno), (unsigned)auinfo.ai_asid);
    errno = 0;
    auditinfo_addr_t out;
    memset(&out, 0, sizeof(out));
    int r2 = getaudit_addr(&out, sizeof(out));
    printf("getaudit_addr r=%d errno=%d (%s) asid=%u\n", r2, errno, strerror(errno), (unsigned)out.ai_asid);
    mach_port_t p = audit_session_self();
    printf("audit_session_self p=%u\n", p);
    return 0;
}
