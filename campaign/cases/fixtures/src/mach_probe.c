#include <mach/mach.h>
#include <mach/mach_time.h>
#include <mach/mach_vm.h>
#include <mach/message.h>
#include <stdio.h>
#include <string.h>

struct probe_msg {
    mach_msg_header_t header;
    int payload;
};

int main(void) {
    mach_vm_address_t addr = 0;
    kern_return_t kr = mach_vm_allocate(mach_task_self(), &addr, 32768, VM_FLAGS_ANYWHERE);
    printf("vm_allocate=%d\n", (int)kr);
    if (kr == KERN_SUCCESS) {
        ((char *)addr)[0] = 'M';
        ((char *)addr)[32767] = 'V';
        printf("vm_readwrite=%d\n", (((char *)addr)[0] == 'M' && ((char *)addr)[32767] == 'V') ? 1 : 0);
        printf("vm_protect=%d\n", (int)mach_vm_protect(mach_task_self(), addr, 32768, FALSE, VM_PROT_READ));
        printf("vm_deallocate=%d\n", (int)mach_vm_deallocate(mach_task_self(), addr, 32768));
    }
    mach_timebase_info_data_t tb;
    memset(&tb, 0, sizeof(tb));
    kr = mach_timebase_info(&tb);
    printf("timebase_kr=%d\n", (int)kr);
    printf("timebase=%u/%u\n", (unsigned)tb.numer, (unsigned)tb.denom);

    mach_port_t port = MACH_PORT_NULL;
    kr = mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &port);
    printf("port_allocate=%d\n", (int)kr);
    if (kr != KERN_SUCCESS)
        return 0;
    kr = mach_port_insert_right(mach_task_self(), port, port, MACH_MSG_TYPE_MAKE_SEND);
    printf("port_insert_right=%d\n", (int)kr);
    struct probe_msg msg;
    memset(&msg, 0, sizeof(msg));
    msg.header.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0);
    msg.header.msgh_size = (mach_msg_size_t)sizeof(msg);
    msg.header.msgh_remote_port = port;
    msg.header.msgh_local_port = MACH_PORT_NULL;
    msg.header.msgh_id = 0x1234;
    msg.payload = 7;
    kr = mach_msg(&msg.header, MACH_SEND_MSG, msg.header.msgh_size, 0, MACH_PORT_NULL,
                  MACH_MSG_TIMEOUT_NONE, MACH_PORT_NULL);
    printf("msg_send=%d\n", (int)kr);
    struct {
        mach_msg_header_t header;
        int payload;
        char trailer[512];
    } recv;
    memset(&recv, 0, sizeof(recv));
    kr = mach_msg(&recv.header, MACH_RCV_MSG, 0, (mach_msg_size_t)sizeof(recv), port,
                  MACH_MSG_TIMEOUT_NONE, MACH_PORT_NULL);
    printf("msg_recv=%d\n", (int)kr);
    if (kr == KERN_SUCCESS) {
        printf("msg_id=%u\n", (unsigned)recv.header.msgh_id);
        printf("msg_payload=%d\n", recv.payload);
    }
    printf("port_destroy=%d\n", (int)mach_port_destroy(mach_task_self(), port));
    return 0;
}
