#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static _Atomic long atomic_counter;
static long plain_counter;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static int cond_ready;
static int cond_signaled;
static _Thread_local long tls_value;
static long tls_results[4];

struct targs {
    int idx;
};

static void *atomic_worker(void *arg) {
    (void)arg;
    for (int i = 0; i < 10000; i++)
        atomic_fetch_add(&atomic_counter, 1);
    return NULL;
}

static void *mutex_worker(void *arg) {
    (void)arg;
    for (int i = 0; i < 5000; i++) {
        pthread_mutex_lock(&mu);
        plain_counter++;
        pthread_mutex_unlock(&mu);
    }
    return NULL;
}

static void *tls_worker(void *arg) {
    struct targs *a = arg;
    tls_value = a->idx + 1;
    for (int i = 0; i < 100; i++)
        tls_value += 0;
    tls_results[a->idx] = tls_value;
    return NULL;
}

static void *cond_worker(void *arg) {
    (void)arg;
    pthread_mutex_lock(&mu);
    while (!cond_ready)
        pthread_cond_wait(&cv, &mu);
    cond_signaled = 1;
    pthread_mutex_unlock(&mu);
    return NULL;
}

int main(void) {
    pthread_t t[4];
    atomic_counter = 0;
    for (int i = 0; i < 4; i++)
        pthread_create(&t[i], NULL, atomic_worker, NULL);
    for (int i = 0; i < 4; i++)
        pthread_join(t[i], NULL);
    printf("atomic_counter=%ld\n", (long)atomic_counter);

    plain_counter = 0;
    for (int i = 0; i < 4; i++)
        pthread_create(&t[i], NULL, mutex_worker, NULL);
    for (int i = 0; i < 4; i++)
        pthread_join(t[i], NULL);
    printf("mutex_counter=%ld\n", plain_counter);

    tls_value = 99;
    struct targs args[4];
    for (int i = 0; i < 4; i++) {
        args[i].idx = i;
        pthread_create(&t[i], NULL, tls_worker, &args[i]);
    }
    for (int i = 0; i < 4; i++)
        pthread_join(t[i], NULL);
    printf("tls_values=%ld,%ld,%ld,%ld\n", tls_results[0], tls_results[1], tls_results[2], tls_results[3]);
    printf("main_tls=%ld\n", tls_value);

    pthread_t cw;
    pthread_create(&cw, NULL, cond_worker, NULL);
    pthread_mutex_lock(&mu);
    cond_ready = 1;
    pthread_cond_signal(&cv);
    pthread_mutex_unlock(&mu);
    pthread_join(cw, NULL);
    printf("cond_signaled=%d\n", cond_signaled);

    pthread_mutex_lock(&mu);
    struct timespec dl;
    clock_gettime(CLOCK_REALTIME, &dl);
    dl.tv_nsec += 20000000;
    if (dl.tv_nsec >= 1000000000L) {
        dl.tv_sec += 1;
        dl.tv_nsec -= 1000000000L;
    }
    int rc = pthread_cond_timedwait(&cv, &mu, &dl);
    pthread_mutex_unlock(&mu);
    printf("timedwait_timedout=%d\n", rc == ETIMEDOUT ? 1 : 0);
    printf("timedwait_errno=%d\n", rc);
    return 0;
}
