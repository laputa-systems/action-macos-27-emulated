#include <stdio.h>
#include "util.h"

int main(void) {
    printf("buildproj_tag=%s\n", f0_tag());
    printf("buildproj_mix=%ld\n", f0_mix(2, 3));
    printf("buildproj_mix2=%ld\n", f0_mix(10, 4));
    return 0;
}
