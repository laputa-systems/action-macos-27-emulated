#include <dispatch/dispatch.h>
#include <stdatomic.h>
#include <stdio.h>

static _Atomic long g_apply_sum;
static _Atomic long g_group_sum;

int main(void) {
    dispatch_queue_t q = dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0);
    dispatch_apply(100, q, ^(size_t i) {
        atomic_fetch_add(&g_apply_sum, (long)i);
    });
    printf("dispatch_apply_sum=%ld\n", (long)g_apply_sum);

    dispatch_group_t g = dispatch_group_create();
    for (int i = 0; i < 4; i++) {
        dispatch_group_async(g, q, ^{
            atomic_fetch_add(&g_group_sum, 10);
        });
    }
    long wr = dispatch_group_wait(g, DISPATCH_TIME_FOREVER);
    printf("dispatch_group_wait=%ld\n", wr);
    printf("dispatch_group_sum=%ld\n", (long)g_group_sum);

    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    long sw1 = dispatch_semaphore_wait(sem, DISPATCH_TIME_NOW);
    printf("sem_wait_empty=%ld\n", sw1);
    dispatch_semaphore_signal(sem);
    long sw2 = dispatch_semaphore_wait(sem, DISPATCH_TIME_FOREVER);
    printf("sem_wait_signaled=%ld\n", sw2);

    dispatch_queue_t serial = dispatch_queue_create("f0.serial", DISPATCH_QUEUE_SERIAL);
    __block long serial_count = 0;
    for (int i = 0; i < 100; i++)
        dispatch_sync(serial, ^{
            serial_count++;
        });
    printf("serial_count=%ld\n", serial_count);
    return 0;
}
