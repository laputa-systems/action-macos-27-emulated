#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    uint32_t size = 4096;
    char *path = malloc(size);
    if (!path)
        return 1;
    while (_NSGetExecutablePath(path, &size) != 0) {
        char *next = realloc(path, size);
        if (!next)
            return 1;
        path = next;
    }
    char *slash = strrchr(path, '/');
    char full[4096];
    if (slash)
        snprintf(full, sizeof(full), "%.*s/libprobe.dylib", (int)(slash - path), path);
    else
        snprintf(full, sizeof(full), "libprobe.dylib");
    void *h = dlopen(full, RTLD_NOW | RTLD_LOCAL);
    printf("dlopen_ok=%d\n", h != NULL ? 1 : 0);
    if (!h) {
        printf("dlerror=%s\n", dlerror());
        return 1;
    }
    int (*add)(int, int) = (int (*)(int, int))dlsym(h, "probe_add");
    int (*value)(void) = (int (*)(void))dlsym(h, "probe_value");
    const char *(*name)(void) = (const char *(*)(void))dlsym(h, "probe_name");
    printf("probe_add=%d\n", add ? add(3, 4) : -1);
    printf("probe_value=%d\n", value ? value() : -1);
    printf("probe_name=%s\n", name ? name() : "missing");
    dlerror();
    void *missing = dlsym(h, "probe_missing_symbol");
    const char *err = dlerror();
    printf("missing_symbol_null=%d\n", missing == NULL ? 1 : 0);
    printf("missing_symbol_error=%d\n", err != NULL ? 1 : 0);
    printf("dlclose_rc=%d\n", dlclose(h));
    free(path);
    return 0;
}
