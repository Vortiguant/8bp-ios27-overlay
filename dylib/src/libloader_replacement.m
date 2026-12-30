// libloader_replacement.m - drop-in replacement for Frameworks/libloader.framework/libloader
// (com.appdome.libloader). Install name is set by the linker to
// @executable_path/Frameworks/libloader.framework/libloader.
//
// `pool` main calls b0(argc, argv, 0, delegateClassString) through its GOT slot and returns
// the result. The original loader patched that slot to UIKit's UIApplicationMain at init;
// this shim forwards the same four arguments directly and exports only `_b0`.
#import <UIKit/UIKit.h>

extern int UIApplicationMain(int argc, char *argv[], NSString *principalClassName,
                             NSString *delegateClassName);

int b0(int argc, char *argv[], NSString *principal, NSString *delegate) {
    return UIApplicationMain(argc, argv, principal, delegate);
}
