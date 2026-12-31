#define _POSIX_C_SOURCE 200809L
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

static sigset_t blocked;
static volatile sig_atomic_t delivered;
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;

static void record(int sig) {
    delivered = sig;
}

static void *receive(void *arg) {
    if (pthread_mutex_lock(&gate) || pthread_mutex_unlock(&gate))
        return arg;
    if (pthread_sigmask(SIG_UNBLOCK, &blocked, NULL))
        return arg;
    return NULL;
}

static int observe(int directed) {
    pthread_t worker;
    void *error;
    sigset_t pending;
    if (pthread_sigmask(SIG_BLOCK, &blocked, NULL) || pthread_mutex_lock(&gate))
        return 1;
    delivered = 0;
    if (pthread_create(&worker, NULL, receive, &worker)) {
        pthread_mutex_unlock(&gate);
        return 2;
    }
    int failure = 0;
    if (directed ? pthread_kill(pthread_self(), SIGURG) : kill(getpid(), SIGURG))
        failure = 3;
    else if (sigpending(&pending) || sigismember(&pending, SIGURG) != 1)
        failure = 4;
    if (pthread_mutex_unlock(&gate) || pthread_join(worker, &error) || error)
        return 5;
    if (failure)
        return failure;
    int early = delivered == SIGURG;
    if (pthread_sigmask(SIG_UNBLOCK, &blocked, NULL) || delivered != SIGURG)
        return 6;
    printf("%s delivered while main blocked=%d\n", directed ? "pthread_kill" : "kill", early);
    return early ? 7 : 0;
}

int main(void) {
    struct sigaction action = {0};
    action.sa_handler = record;
    if (sigemptyset(&action.sa_mask) || sigaction(SIGURG, &action, NULL) ||
        sigemptyset(&blocked) || sigaddset(&blocked, SIGURG))
        return 8;
    int control = observe(1);
    return control ? control : observe(0);
}
