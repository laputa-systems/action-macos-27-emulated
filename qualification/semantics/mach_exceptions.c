/* Differential semantics: Mach exception delivery for a faulting thread.
 *
 * Run natively on macOS 27.3 (oracle) and inside Darling (guest); outputs must match.
 * A task exception port receives the EXC_BAD_ACCESS message for a NULL write; the message
 * names the faulting thread; a KERN_SUCCESS reply is accepted.
 */
#include <mach/mach.h>
#include <mach/exception_types.h>
#if __has_include(<mach/exc.h>)
#include <mach/exc.h>
#else
/* The cross toolchain's bundled macOS headers have no MIG-generated mach/exc.h. These are the
 * ABI layouts of the exception_raise request and reply messages (verified with the macOS SDK:
 * 76 and 36 bytes; body at 24, thread 28, task 40, NDR 52, exception 60, codeCnt 64, code 68). */
typedef struct {
    mach_msg_header_t Head;
    mach_msg_body_t msgh_body;
    mach_msg_port_descriptor_t thread;
    mach_msg_port_descriptor_t task;
    NDR_record_t NDR;
    exception_type_t exception;
    mach_msg_type_number_t codeCnt;
    integer_t code[2];
} __Request__exception_raise_t;
typedef struct {
    mach_msg_header_t Head;
    NDR_record_t NDR;
    kern_return_t RetCode;
} __Reply__exception_raise_t;
#endif
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static void *faulter(void *arg) {
    (void)arg;
    *(volatile int *)0 = 1;
    return NULL;
}

int main(void) {
    mach_port_t port = MACH_PORT_NULL;
    kern_return_t kr = mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &port);
    printf("port_allocate: %s\n", kr == KERN_SUCCESS ? "ok" : "failed");
    kr = mach_port_insert_right(mach_task_self(), port, port, MACH_MSG_TYPE_MAKE_SEND);
    printf("insert_right: %s\n", kr == KERN_SUCCESS ? "ok" : "failed");
    kr = task_set_exception_ports(mach_task_self(), EXC_MASK_BAD_ACCESS, port,
                                  EXCEPTION_DEFAULT, THREAD_STATE_NONE);
    printf("set_exception_ports: %s\n", kr == KERN_SUCCESS ? "ok" : "failed");
    if (kr != KERN_SUCCESS) {
        fflush(stdout);
        return 0;
    }

    pthread_t thread;
    int pr = pthread_create(&thread, NULL, faulter, NULL);
    printf("thread_create: %s\n", pr == 0 ? "ok" : "failed");

    /* The kernel's exception message can carry extra trailing data (audit token), so receive
     * into a large buffer and decode the exc.h layout from its head. */
    union {
        __Request__exception_raise_t req;
        unsigned char raw[1024];
    } buf;
    memset(&buf, 0, sizeof buf);
    mach_msg_return_t mr = mach_msg((mach_msg_header_t *)buf.raw, MACH_RCV_MSG, 0, sizeof buf, port,
                                    MACH_MSG_TIMEOUT_NONE, MACH_PORT_NULL);
    const __Request__exception_raise_t *reqp = &buf.req;
    printf("receive: %s\n", mr == MACH_MSG_SUCCESS ? "ok" : "failed");
    if (mr != MACH_MSG_SUCCESS) {
        fflush(stdout);
        return 0;
    }
    printf("message: id=%d size=%d\n", (int)buf.req.Head.msgh_id, (int)buf.req.Head.msgh_size);
    printf("exception: type=%s codes=%d\n",
           reqp->exception == EXC_BAD_ACCESS ? "EXC_BAD_ACCESS" : "other",
           reqp->codeCnt);
    printf("exception: fault=%s\n",
           reqp->codeCnt > 0 && reqp->code[0] == KERN_INVALID_ADDRESS ? "KERN_INVALID_ADDRESS" : "other");
    printf("exception: faulting_thread=%s\n", reqp->thread.name != MACH_PORT_NULL ? "present" : "absent");

    __Reply__exception_raise_t rep;
    memset(&rep, 0, sizeof rep);
    rep.Head.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0);
    rep.Head.msgh_size = sizeof(mach_msg_header_t);
    rep.Head.msgh_remote_port = reqp->Head.msgh_remote_port;
    rep.Head.msgh_local_port = MACH_PORT_NULL;
    rep.Head.msgh_id = reqp->Head.msgh_id + 100;
    mr = mach_msg(&rep.Head, MACH_SEND_MSG, sizeof(mach_msg_header_t), 0, MACH_PORT_NULL,
                  MACH_MSG_TIMEOUT_NONE, MACH_PORT_NULL);
    printf("reply: %s\n", mr == MACH_MSG_SUCCESS ? "ok" : "failed");
    fflush(stdout);
    _exit(0);
}
