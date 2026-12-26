#include "util.h"

long f0_mix(long a, long b) {
    return a * 31 + b * 17;
}

const char *f0_tag(void) {
    return "buildproj-v1";
}
