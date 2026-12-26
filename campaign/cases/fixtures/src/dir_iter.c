#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

struct row {
    char name[256];
    unsigned char type;
};

static int cmp_row(const void *a, const void *b) {
    return strcmp(((const struct row *)a)->name, ((const struct row *)b)->name);
}

int main(void) {
    umask(0);
    if (mkdir("dir", 0755) != 0)
        return 1;
    FILE *f = fopen("dir/a", "w");
    if (!f)
        return 1;
    fclose(f);
    f = fopen("dir/b", "w");
    if (!f)
        return 1;
    fclose(f);
    f = fopen("dir/c", "w");
    if (!f)
        return 1;
    fclose(f);
    if (mkdir("dir/sub", 0755) != 0)
        return 1;
    if (symlink("a", "dir/link") != 0)
        return 1;
    DIR *d = opendir("dir");
    if (!d)
        return 1;
    struct row rows[64];
    int n = 0;
    struct dirent *e;
    while ((e = readdir(d)) != NULL) {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, ".."))
            continue;
        if (n >= 64)
            return 1;
        snprintf(rows[n].name, sizeof(rows[n].name), "%s", e->d_name);
        rows[n].type = e->d_type;
        n++;
    }
    closedir(d);
    qsort(rows, (size_t)n, sizeof(rows[0]), cmp_row);
    printf("count=%d\n", n);
    for (int i = 0; i < n; i++) {
        printf("entry=%s\n", rows[i].name);
        printf("type.%s=%u\n", rows[i].name, (unsigned)rows[i].type);
    }
    return 0;
}
