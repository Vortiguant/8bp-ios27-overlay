// VersionFence.mm - cached CFBundleShortVersionString check, fail closed.
#import <Foundation/Foundation.h>

#include "VersionFence.h"
#include "Offsets.h"

#include <atomic>
#include <cstring>

namespace {

constexpr const char *kExpectedVersion = GAMETOOLS_OFFSETS_VERSION;
std::atomic<int> gFenceState{0}; // 0 = unknown, 1 = ok, 2 = mismatch

} // namespace

bool fence_ok(void) {
    const int cached = gFenceState.load(std::memory_order_acquire);
    if (cached != 0) {
        return cached == 1;
    }

    bool ok = false;
    @autoreleasepool {
        NSDictionary *info = NSBundle.mainBundle.infoDictionary;
        if ([info isKindOfClass:[NSDictionary class]]) {
            id value = info[@"CFBundleShortVersionString"];
            if ([value isKindOfClass:[NSString class]]) {
                const char *utf8 = [(NSString *)value UTF8String];
                if (utf8 != nullptr) {
                    ok = std::strcmp(utf8, kExpectedVersion) == 0;
                }
            }
        }
    }
    gFenceState.store(ok ? 1 : 2, std::memory_order_release);
    return ok;
}
