#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

int main(void) {
    time_t t = 1798340447;
    struct tm ltb;
    struct tm *l = localtime_r(&t, &ltb);
    if (l != NULL)
        printf("loc=%04d-%02d-%02dT%02d:%02d:%02d zone=%s off=%ld isdst=%d\n", l->tm_year + 1900,
               l->tm_mon + 1, l->tm_mday, l->tm_hour, l->tm_min, l->tm_sec,
               l->tm_zone ? l->tm_zone : "(null)", (long)l->tm_gmtoff, l->tm_isdst);
    else
        printf("loc=(null)\n");
    fflush(stdout);
    struct tm tm;
    memset(&tm, 0, sizeof(tm));
    tm.tm_year = 126;
    tm.tm_mon = 11;
    tm.tm_mday = 32;
    tm.tm_hour = 25;
    tm.tm_min = 61;
    tm.tm_sec = 70;
    time_t e = timegm(&tm);
    printf("norm=%ld fields=%04d-%02d-%02dT%02d:%02d:%02d\n", (long)e, tm.tm_year + 1900,
           tm.tm_mon + 1, tm.tm_mday, tm.tm_hour, tm.tm_min, tm.tm_sec);
    fflush(stdout);
    printf("tz=%s\n", getenv("TZ") ? getenv("TZ") : "(unset)");
    return 0;
}
