#include <dlfcn.h>
#include <stddef.h>

/* Darwin 27 identity policy (a): the CoreFoundation system version dictionary
   backs sw_vers and Foundation's ProcessInfo. Darling's image ships its own
   SystemVersion.plist (26.4/25E246), so present the recorded Darwin 27.3.1
   (26C91) epoch here, matching src/identity.c. */

typedef const void *compat_cf_type;
typedef unsigned long compat_cf_index;
typedef unsigned int compat_cf_string_encoding;

typedef compat_cf_type (*compat_cf_string_create_fn)(const void *, const char *, compat_cf_string_encoding);
typedef compat_cf_type (*compat_cf_dictionary_create_fn)(const void *, const void **, const void **, compat_cf_index, const void *, const void *);
typedef void (*compat_cf_release_fn)(compat_cf_type);
typedef compat_cf_type (*compat_copy_version_dictionary_fn)(void);

#define COMPAT_CF_UTF8 0x08000100U

static const char *const compat_version_keys[] = {
    "ProductName", "ProductVersion", "ProductUserVisibleVersion",
    "ProductBuildVersion", "iOSSupportVersion", "ProductCopyright",
};
static const char *const compat_version_values[] = {
    "macOS", "27.3.1", "27.3.1", "26C91", "27.3.1", "2012-2023 Lubos Dolezel",
};

compat_cf_type compat_copy_system_version_dictionary(void) __asm("__CFCopySystemVersionDictionary");
compat_cf_type compat_copy_server_version_dictionary(void) __asm("__CFCopyServerVersionDictionary");

static compat_cf_type compat_real_system_version_dictionary(void) {
    compat_copy_version_dictionary_fn real =
        (compat_copy_version_dictionary_fn)dlsym(RTLD_NEXT, "_CFCopySystemVersionDictionary");
    if (real == NULL || (void *)real == (void *)compat_copy_system_version_dictionary)
        return NULL;
    return real();
}

compat_cf_type compat_copy_system_version_dictionary(void) {
    compat_cf_string_create_fn create_string =
        (compat_cf_string_create_fn)dlsym(RTLD_DEFAULT, "CFStringCreateWithCString");
    compat_cf_dictionary_create_fn create_dictionary =
        (compat_cf_dictionary_create_fn)dlsym(RTLD_DEFAULT, "CFDictionaryCreate");
    compat_cf_release_fn release = (compat_cf_release_fn)dlsym(RTLD_DEFAULT, "CFRelease");
    const void *key_callbacks = dlsym(RTLD_DEFAULT, "kCFTypeDictionaryKeyCallBacks");
    const void *value_callbacks = dlsym(RTLD_DEFAULT, "kCFTypeDictionaryValueCallBacks");
    if (create_string == NULL || create_dictionary == NULL || release == NULL ||
        key_callbacks == NULL || value_callbacks == NULL)
        return compat_real_system_version_dictionary();
    const size_t count = sizeof(compat_version_keys) / sizeof(compat_version_keys[0]);
    compat_cf_type keys[sizeof(compat_version_keys) / sizeof(compat_version_keys[0])];
    compat_cf_type values[sizeof(compat_version_keys) / sizeof(compat_version_keys[0])];
    for (size_t i = 0; i < count; i++) {
        keys[i] = create_string(NULL, compat_version_keys[i], COMPAT_CF_UTF8);
        values[i] = create_string(NULL, compat_version_values[i], COMPAT_CF_UTF8);
        if (keys[i] == NULL || values[i] == NULL) {
            for (size_t j = 0; j <= i; j++) {
                if (keys[j] != NULL)
                    release(keys[j]);
                if (values[j] != NULL)
                    release(values[j]);
            }
            return compat_real_system_version_dictionary();
        }
    }
    compat_cf_type dictionary =
        create_dictionary(NULL, keys, values, (compat_cf_index)count, key_callbacks, value_callbacks);
    for (size_t i = 0; i < count; i++) {
        release(keys[i]);
        release(values[i]);
    }
    return dictionary;
}

compat_cf_type compat_copy_server_version_dictionary(void) {
    /* macOS client has no /System/Library/CoreServices/ServerVersion.plist;
       CoreFoundation returns NULL and callers fall through to the system
       dictionary. */
    return NULL;
}
