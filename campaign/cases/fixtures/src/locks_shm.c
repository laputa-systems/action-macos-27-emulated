#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

int main(void) {
    umask(0);
    const char *nm = "/f0probe_shm";
    shm_unlink(nm);
    errno = 0;
    int fd = shm_open(nm, O_CREAT | O_EXCL | O_RDWR, 0600);
    printf("shm_open=%d\n", fd >= 0 ? 0 : -1);
    if (fd < 0) {
        printf("shm_open_errno=%d\n", errno);
        return 1;
    }
    printf("shm_ftruncate=%d\n", ftruncate(fd, 4096));
    void *p = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    printf("shm_mmap=%d\n", p != MAP_FAILED ? 0 : -1);
    if (p != MAP_FAILED) {
        ((char *)p)[0] = 'S';
        printf("shm_byte=%c\n", ((char *)p)[0]);
        printf("shm_munmap=%d\n", munmap(p, 4096));
    }
    close(fd);
    printf("shm_unlink=%d\n", shm_unlink(nm));

    int lf = open("lockfile", O_CREAT | O_RDWR, 0644);
    struct flock fl;
    memset(&fl, 0, sizeof(fl));
    fl.l_type = F_WRLCK;
    fl.l_whence = SEEK_SET;
    errno = 0;
    printf("lock_parent=%d\n", fcntl(lf, F_SETLK, &fl));
    struct flock gl;
    memset(&gl, 0, sizeof(gl));
    gl.l_type = F_WRLCK;
    gl.l_whence = SEEK_SET;
    errno = 0;
    int rc = fcntl(lf, F_GETLK, &gl);
    printf("getlk_rc=%d\n", rc);
    printf("getlk_type=%d\n", (int)gl.l_type);
    fflush(NULL);
    pid_t ch = fork();
    if (ch == 0) {
        struct flock cfl;
        memset(&cfl, 0, sizeof(cfl));
        cfl.l_type = F_WRLCK;
        cfl.l_whence = SEEK_SET;
        errno = 0;
        int r = fcntl(lf, F_SETLK, &cfl);
        printf("child_lock_rc=%d\n", r);
        printf("child_lock_errno=%d\n", r == 0 ? 0 : errno);
        fflush(stdout);
        _exit(0);
    }
    int st = 0;
    waitpid(ch, &st, 0);
    fl.l_type = F_UNLCK;
    errno = 0;
    printf("unlock_parent=%d\n", fcntl(lf, F_SETLK, &fl));
    close(lf);
    unlink("lockfile");
    return 0;
}
