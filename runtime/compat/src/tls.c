#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define TLS_TZIF_MAX_BYTES (1024 * 1024)
#define TLS_ZONE_MAX 64

struct tls_tzinfo {
    int32_t gmtoff;
    unsigned char isdst;
    unsigned char abbrind;
};

struct tls_tzdata {
    unsigned char *bytes;
    size_t len;
    int64_t *transitions;
    size_t transition_count;
    unsigned char *type_indices;
    struct tls_tzinfo *types;
    size_t type_count;
    const char *abbrevs;
    size_t abbrev_count;
};

static long long tls_floor_div(long long value, long long divisor) {
    long long q = value / divisor;
    long long r = value % divisor;
    if (r < 0) {
        r += divisor;
        q--;
    }
    return q;
}

static void tls_civil_from_days(long long days, int *year, int *month, int *day) {
    long long z = days + 719468;
    long long era = (z >= 0 ? z : z - 146096) / 146097;
    unsigned long doe = (unsigned long)(z - era * 146097);
    unsigned long yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    long long y = (long long)yoe + era * 400;
    unsigned long doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    unsigned long mp = (5 * doy + 2) / 153;
    unsigned long d = doy - (153 * mp + 2) / 5 + 1;
    unsigned long m = mp < 10 ? mp + 3 : mp - 9;
    *year = (int)(y + (m <= 2));
    *month = (int)m;
    *day = (int)d;
}

static int tls_is_leap(int year) {
    return (year % 4 == 0 && year % 100 != 0) || year % 400 == 0;
}

static long long tls_days_from_civil(long long year, unsigned month, unsigned day) {
    long long y = year - (month <= 2 ? 1 : 0);
    long long era = (y >= 0 ? y : y - 399) / 400;
    unsigned long yoe = (unsigned long)(y - era * 400);
    unsigned long doy = (153 * (month + (month > 2 ? (unsigned)-3 : 9)) + 2) / 5 + day - 1;
    unsigned long doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + (long long)doe - 719468;
}

static long long tls_floor_mod(long long value, long long divisor) {
    long long r = value % divisor;
    if (r < 0)
        r += divisor;
    return r;
}

static void tls_fill_utc(struct tm *out, long long epoch, int gmtoff, int isdst, const char *zone) {
    static const int month_offsets[12] = { 0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334 };
    memset(out, 0, sizeof(*out));
    long long adjusted = epoch + gmtoff;
    long long days = tls_floor_div(adjusted, 86400);
    long long secs = adjusted - days * 86400;
    int year, month, day;
    tls_civil_from_days(days, &year, &month, &day);
    out->tm_hour = (int)(secs / 3600);
    out->tm_min = (int)((secs % 3600) / 60);
    out->tm_sec = (int)(secs % 60);
    out->tm_mday = day;
    out->tm_mon = month - 1;
    out->tm_year = year - 1900;
    int wday = (int)((days + 4) % 7);
    if (wday < 0)
        wday += 7;
    out->tm_wday = wday;
    int yday = month_offsets[month - 1] + day - 1;
    if (month > 2 && tls_is_leap(year))
        yday++;
    out->tm_yday = yday;
    out->tm_isdst = isdst;
    out->tm_gmtoff = gmtoff;
    out->tm_zone = (char *)zone;
}

struct tm *gmtime_r(const time_t *timep, struct tm *result) {
    if (timep == NULL || result == NULL) {
        errno = EINVAL;
        return NULL;
    }
    tls_fill_utc(result, (long long)*timep, 0, 0, "UTC");
    return result;
}

struct tm *localtime_r(const time_t *timep, struct tm *result);

static __thread struct tm tls_gmtime_buf;
static __thread struct tm tls_localtime_buf;
static __thread char tls_zone_name[TLS_ZONE_MAX];

struct tm *gmtime(const time_t *timep) {
    time_t value = timep != NULL ? *timep : time(NULL);
    return gmtime_r(&value, &tls_gmtime_buf);
}

static int tls_read_be32(const unsigned char *p) {
    return (int)(((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3]);
}

static int64_t tls_read_be64(const unsigned char *p) {
    uint64_t hi = (uint32_t)tls_read_be32(p);
    uint64_t lo = (uint32_t)tls_read_be32(p + 4);
    return (int64_t)((hi << 32) | lo);
}

static void tls_tzdata_free(struct tls_tzdata *data) {
    free(data->bytes);
    free(data->transitions);
    free(data->type_indices);
    free(data->types);
    memset(data, 0, sizeof(*data));
}

static int tls_tzif_parse_block(struct tls_tzdata *data, size_t offset, int time64, size_t *next_offset) {
    if (offset + 44 > data->len)
        return 0;
    if (memcmp(data->bytes + offset, "TZif", 4) != 0)
        return 0;
    const unsigned char *header = data->bytes + offset;
    size_t ttisgmtcnt = (uint32_t)tls_read_be32(header + 20);
    size_t ttisstdcnt = (uint32_t)tls_read_be32(header + 24);
    size_t leapcnt = (uint32_t)tls_read_be32(header + 28);
    size_t timecnt = (uint32_t)tls_read_be32(header + 32);
    size_t typecnt = (uint32_t)tls_read_be32(header + 36);
    size_t charcnt = (uint32_t)tls_read_be32(header + 40);
    if (timecnt > 100000 || typecnt == 0 || typecnt > 256 || charcnt > 65536 || leapcnt > 100000)
        return 0;
    size_t pos = offset + 44;
    size_t times_size = timecnt * (time64 ? 8 : 4);
    size_t block_size = times_size + timecnt + typecnt * 6 + charcnt + leapcnt * (time64 ? 12 : 8) + ttisstdcnt + ttisgmtcnt;
    if (pos + block_size > data->len)
        return 0;
    int64_t *transitions = calloc(timecnt ? timecnt : 1, sizeof(int64_t));
    unsigned char *type_indices = calloc(timecnt ? timecnt : 1, 1);
    struct tls_tzinfo *types = calloc(typecnt, sizeof(*types));
    if (transitions == NULL || type_indices == NULL || types == NULL) {
        free(transitions);
        free(type_indices);
        free(types);
        return 0;
    }
    for (size_t i = 0; i < timecnt; i++) {
        if (time64)
            transitions[i] = tls_read_be64(data->bytes + pos + i * 8);
        else
            transitions[i] = (int32_t)(uint32_t)tls_read_be32(data->bytes + pos + i * 4);
    }
    pos += times_size;
    for (size_t i = 0; i < timecnt; i++) {
        type_indices[i] = data->bytes[pos + i];
        if (type_indices[i] >= typecnt) {
            free(transitions);
            free(type_indices);
            free(types);
            return 0;
        }
    }
    pos += timecnt;
    for (size_t i = 0; i < typecnt; i++) {
        types[i].gmtoff = (int32_t)tls_read_be32(data->bytes + pos + i * 6);
        types[i].isdst = data->bytes[pos + i * 6 + 4];
        types[i].abbrind = data->bytes[pos + i * 6 + 5];
        if (types[i].abbrind >= charcnt) {
            free(transitions);
            free(type_indices);
            free(types);
            return 0;
        }
    }
    pos += typecnt * 6;
    const char *abbrevs = (const char *)(data->bytes + pos);
    pos += charcnt;
    pos += leapcnt * (time64 ? 12 : 8);
    pos += ttisstdcnt;
    pos += ttisgmtcnt;
    free(data->transitions);
    free(data->type_indices);
    free(data->types);
    data->transitions = transitions;
    data->transition_count = timecnt;
    data->type_indices = type_indices;
    data->types = types;
    data->type_count = typecnt;
    data->abbrevs = abbrevs;
    data->abbrev_count = charcnt;
    if (next_offset != NULL)
        *next_offset = pos;
    return 1;
}

static int tls_tzdata_load(const char *path, struct tls_tzdata *data) {
    memset(data, 0, sizeof(*data));
    FILE *handle = fopen(path, "rb");
    if (handle == NULL)
        return 0;
    if (fseek(handle, 0, SEEK_END) != 0) {
        fclose(handle);
        return 0;
    }
    long size = ftell(handle);
    if (size <= 0 || size > TLS_TZIF_MAX_BYTES) {
        fclose(handle);
        return 0;
    }
    if (fseek(handle, 0, SEEK_SET) != 0) {
        fclose(handle);
        return 0;
    }
    unsigned char *bytes = malloc((size_t)size);
    if (bytes == NULL) {
        fclose(handle);
        return 0;
    }
    size_t got = fread(bytes, 1, (size_t)size, handle);
    fclose(handle);
    if (got != (size_t)size) {
        free(bytes);
        return 0;
    }
    data->bytes = bytes;
    data->len = got;
    size_t next = 0;
    if (!tls_tzif_parse_block(data, 0, 0, &next)) {
        tls_tzdata_free(data);
        return 0;
    }
    if (got > 4 && (bytes[4] == '2' || bytes[4] == '3' || bytes[4] == '4')) {
        if (next + 44 <= got && memcmp(bytes + next, "TZif", 4) == 0) {
            size_t after = 0;
            if (!tls_tzif_parse_block(data, next, 1, &after)) {
                tls_tzdata_free(data);
                return 0;
            }
        }
    }
    return 1;
}

static void tls_tzdata_lookup(const struct tls_tzdata *data, long long epoch, int *gmtoff, int *isdst,
                              const char **abbr) {
    size_t type_index = 0;
    int chosen = 0;
    if (data->transition_count > 0) {
        if (epoch >= data->transitions[0]) {
            size_t lo = 0;
            size_t hi = data->transition_count;
            while (lo < hi) {
                size_t mid = lo + (hi - lo) / 2;
                if (data->transitions[mid] <= epoch)
                    lo = mid + 1;
                else
                    hi = mid;
            }
            if (lo > 0) {
                type_index = data->type_indices[lo - 1];
                chosen = 1;
            }
        }
    }
    if (!chosen) {
        type_index = 0;
        for (size_t i = 0; i < data->type_count; i++) {
            if (data->types[i].isdst == 0) {
                type_index = i;
                break;
            }
        }
    }
    struct tls_tzinfo info = data->types[type_index];
    *gmtoff = info.gmtoff;
    *isdst = info.isdst != 0 ? 1 : 0;
    *abbr = data->abbrevs + info.abbrind;
}

struct tm *localtime_r(const time_t *timep, struct tm *result) {
    if (timep == NULL || result == NULL) {
        errno = EINVAL;
        return NULL;
    }
    const char *tz = getenv("TZ");
    char path[1024];
    int have_path = 0;
    if (tz == NULL) {
        strcpy(path, "/etc/localtime");
        have_path = 1;
    } else {
        if (tz[0] == ':')
            tz++;
        if (tz[0] == '\0') {
            tls_fill_utc(result, (long long)*timep, 0, 0, "UTC");
            return result;
        }
        if (tz[0] == '/') {
            snprintf(path, sizeof(path), "%s", tz);
            have_path = 1;
        } else {
            snprintf(path, sizeof(path), "/usr/share/zoneinfo/%s", tz);
            have_path = 1;
        }
    }
    struct tls_tzdata data;
    if (!have_path || !tls_tzdata_load(path, &data)) {
        tls_fill_utc(result, (long long)*timep, 0, 0, "UTC");
        return result;
    }
    int gmtoff = 0;
    int isdst = 0;
    const char *abbr = "UTC";
    tls_tzdata_lookup(&data, (long long)*timep, &gmtoff, &isdst, &abbr);
    size_t abbr_len = strlen(abbr);
    if (abbr_len >= sizeof(tls_zone_name))
        abbr_len = sizeof(tls_zone_name) - 1;
    memcpy(tls_zone_name, abbr, abbr_len);
    tls_zone_name[abbr_len] = '\0';
    tls_fill_utc(result, (long long)*timep, gmtoff, isdst, tls_zone_name);
    tls_tzdata_free(&data);
    return result;
}

struct tm *localtime(const time_t *timep) {
    time_t value = timep != NULL ? *timep : time(NULL);
    return localtime_r(&value, &tls_localtime_buf);
}

time_t timegm(struct tm *tm) {
    if (tm == NULL) {
        errno = EINVAL;
        return (time_t)-1;
    }
    long long year = (long long)tm->tm_year + 1900;
    long long month_adjust = tls_floor_div((long long)tm->tm_mon, 12);
    long long month = (long long)tm->tm_mon - month_adjust * 12;
    year += month_adjust;
    long long days = tls_days_from_civil(year, (unsigned)(month + 1), 1) + ((long long)tm->tm_mday - 1);
    long long epoch = days * 86400LL + (long long)tm->tm_hour * 3600LL + (long long)tm->tm_min * 60LL + tm->tm_sec;
    long long normalized_days = tls_floor_div(epoch, 86400);
    long long normalized_secs = epoch - normalized_days * 86400;
    int year_out, month_out, day_out;
    tls_civil_from_days(normalized_days, &year_out, &month_out, &day_out);
    tm->tm_sec = (int)(normalized_secs % 60);
    tm->tm_min = (int)((normalized_secs % 3600) / 60);
    tm->tm_hour = (int)(normalized_secs / 3600);
    tm->tm_mday = day_out;
    tm->tm_mon = month_out - 1;
    tm->tm_year = year_out - 1900;
    int wday = (int)tls_floor_mod(normalized_days + 4, 7);
    tm->tm_wday = wday;
    static const int month_offsets[12] = { 0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334 };
    int yday = month_offsets[month_out - 1] + day_out - 1;
    if (month_out > 2 && tls_is_leap(year_out))
        yday++;
    tm->tm_yday = yday;
    tm->tm_isdst = 0;
    tm->tm_gmtoff = 0;
    tm->tm_zone = "UTC";
    return (time_t)epoch;
}

void tzset(void) {}
