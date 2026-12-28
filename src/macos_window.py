"""Let Daniel's window float over other apps in full screen on macOS, and hide it without a fuss."""

# "topmost" isn't enough there: a full screen app gets a Space of its own, and macOS only lets a window
# into it if the window asks to join every Space as a full screen auxiliary, and its app is an accessory
# (no Dock icon or menu bar). Tk can't ask for either, so this talks to AppKit directly.

import ctypes
import sys

AVAILABLE = sys.platform == "darwin"

ACCESSORY = 1  # NSApplicationActivationPolicyAccessory

# NSWindowCollectionBehavior
CAN_JOIN_ALL_SPACES = 1 << 0
MOVE_TO_ACTIVE_SPACE = 1 << 1
FULL_SCREEN_PRIMARY = 1 << 7
FULL_SCREEN_AUXILIARY = 1 << 8
WANTED = CAN_JOIN_ALL_SPACES | FULL_SCREEN_AUXILIARY
CONFLICTING = MOVE_TO_ACTIVE_SPACE | FULL_SCREEN_PRIMARY

# NSActivityUserInitiatedAllowingIdleSystemSleep
STAY_AWAKE = 0x00EFFFFF

ACTIVATE_IGNORING_OTHER_APPS = 1 << 1  # NSApplicationActivationOptions
ON_SCREEN_ONLY = 1 << 0  # CGWindowListOption

if AVAILABLE:
    _objc = ctypes.PyDLL("/usr/lib/libobjc.A.dylib")
    _objc.objc_getClass.restype = ctypes.c_void_p
    _objc.objc_getClass.argtypes = (ctypes.c_char_p,)
    _objc.sel_registerName.restype = ctypes.c_void_p
    _objc.sel_registerName.argtypes = (ctypes.c_char_p,)

    _graphics = ctypes.PyDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    _graphics.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
    _graphics.CGWindowListCopyWindowInfo.argtypes = (ctypes.c_uint32, ctypes.c_uint32)
    _graphics.CFRelease = ctypes.PyDLL(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    ).CFRelease
    _graphics.CFRelease.restype = None
    _graphics.CFRelease.argtypes = (ctypes.c_void_p,)


def _send(obj, selector, *args, returns=ctypes.c_void_p):
    """Send an Objective-C message; args are (ctype, value) pairs."""
    types = [t for t, _ in args]
    # objc_msgSend has to be called with the exact signature of the method.
    call = ctypes.PYFUNCTYPE(returns, ctypes.c_void_p, ctypes.c_void_p, *types)(("objc_msgSend", _objc))
    return call(obj, _objc.sel_registerName(selector), *(v for _, v in args))


def _post(obj, selector, *args):
    """Queue a message on the main run loop instead of sending it now.

    Changing a window can make AppKit call back into Tk, and from there into Python. That is only safe
    from Tk's own event loop: doing it inside a call made by Python crashes the interpreter."""
    sel = _objc.sel_registerName(selector)
    signature = _send(obj, b"methodSignatureForSelector:", (ctypes.c_void_p, sel))
    call = _send(
        _objc.objc_getClass(b"NSInvocation"), b"invocationWithMethodSignature:", (ctypes.c_void_p, signature)
    )
    _send(call, b"setTarget:", (ctypes.c_void_p, obj), returns=None)
    _send(call, b"setSelector:", (ctypes.c_void_p, sel), returns=None)
    for i, (ctype, value) in enumerate(args):
        # arguments 0 and 1 are the object and the selector. the value is copied from memory during the
        # call, so it needs a name to stay alive until then.
        box = ctype(value)
        _send(
            call, b"setArgument:atIndex:",
            (ctypes.c_void_p, ctypes.addressof(box)), (ctypes.c_long, i + 2), returns=None,
        )
        del box
    # keeps the object alive until the call is made: some, like another running app, are gone by then.
    _send(call, b"retainArguments", returns=None)
    _send(
        call, b"performSelectorOnMainThread:withObject:waitUntilDone:",
        (ctypes.c_void_p, _objc.sel_registerName(b"invoke")), (ctypes.c_void_p, None), (ctypes.c_bool, False),
        returns=None,
    )


def _windows():
    app = _send(_objc.objc_getClass(b"NSApplication"), b"sharedApplication")
    windows = _send(app, b"windows")
    count = _send(windows, b"count", returns=ctypes.c_ulong)
    return [_send(windows, b"objectAtIndex:", (ctypes.c_ulong, i)) for i in range(count)]


_hidden = []
_awake = None


def hide():
    """Take Daniel's window off the screen. Call from the main thread only.

    Tk's own withdraw and deiconify would take the keyboard from osu! when the window comes back."""
    global _awake
    for window in _windows():
        if _send(window, b"isVisible", returns=ctypes.c_bool):
            _post(window, b"orderOut:", (ctypes.c_void_p, None))
            _hidden.append(window)
    if _awake is None:
        # macOS slows down apps with nothing on screen, which would make the window late to come back.
        info = _send(_objc.objc_getClass(b"NSProcessInfo"), b"processInfo")
        reason = _send(
            _objc.objc_getClass(b"NSString"), b"stringWithUTF8String:", (ctypes.c_char_p, b"Following osu!")
        )
        token = _send(
            info, b"beginActivityWithOptions:reason:", (ctypes.c_uint64, STAY_AWAKE), (ctypes.c_void_p, reason)
        )
        _awake = _send(token, b"retain")


def show():
    """Put the window back on top without activating Daniel. Call from the main thread only."""
    global _awake
    for window in _hidden:
        _post(window, b"orderFrontRegardless")
    _hidden.clear()
    if _awake is not None:
        info = _send(_objc.objc_getClass(b"NSProcessInfo"), b"processInfo")
        _send(info, b"endActivity:", (ctypes.c_void_p, _awake), returns=None)
        _send(_awake, b"release", returns=None)
        _awake = None


def is_active():
    """Say whether Daniel has the keyboard."""
    app = _send(_objc.objc_getClass(b"NSApplication"), b"sharedApplication")
    return _send(app, b"isActive", returns=ctypes.c_bool)


def activate():
    """Bring Daniel's window up and give it the keyboard. Call from the main thread only."""
    app = _send(_objc.objc_getClass(b"NSApplication"), b"sharedApplication")
    _post(app, b"activateIgnoringOtherApps:", (ctypes.c_bool, True))
    for window in _windows():
        if _send(window, b"canBecomeKeyWindow", returns=ctypes.c_bool):
            _post(window, b"makeKeyAndOrderFront:", (ctypes.c_void_p, None))


def _number(info, key):
    """Get a number from the description of a window, 0 if it isn't there."""
    value = _send(info, b"objectForKey:", (ctypes.c_void_p, ctypes.c_void_p.in_dll(_graphics, key)))
    return _send(value, b"intValue", returns=ctypes.c_int) if value else 0


def front_pid():
    """Get the process id of the app in front, the one with the menu bar."""
    workspace = _send(_objc.objc_getClass(b"NSWorkspace"), b"sharedWorkspace")
    app = _send(workspace, b"frontmostApplication")
    return _send(app, b"processIdentifier", returns=ctypes.c_int) if app else None


def is_on_screen(pid):
    """Say whether an app has a window on screen: not minimised, hidden or in another Space."""
    windows = _graphics.CGWindowListCopyWindowInfo(ON_SCREEN_ONLY, 0)
    if not windows:
        return True  # can't tell, so don't act on it
    try:
        for i in range(_send(windows, b"count", returns=ctypes.c_ulong)):
            info = _send(windows, b"objectAtIndex:", (ctypes.c_ulong, i))
            if _number(info, "kCGWindowOwnerPID") == pid and _number(info, "kCGWindowLayer") == 0:
                return True
    finally:
        _graphics.CFRelease(windows)
    return False


def activate_app(pid):
    """Give another app the keyboard. Call from the main thread only."""
    running = _objc.objc_getClass(b"NSRunningApplication")
    app = _send(running, b"runningApplicationWithProcessIdentifier:", (ctypes.c_int, pid))
    if app:
        _post(app, b"activateWithOptions:", (ctypes.c_ulong, ACTIVATE_IGNORING_OTHER_APPS))


def float_over_full_screen():
    """Set this app's windows up to show over full screen apps. Call from the main thread only.

    Tk sets its own behaviour again when a window changes, so this is meant to be called now and then."""
    app = _send(_objc.objc_getClass(b"NSApplication"), b"sharedApplication")
    if _send(app, b"activationPolicy", returns=ctypes.c_long) != ACCESSORY:
        _post(app, b"setActivationPolicy:", (ctypes.c_long, ACCESSORY))

    for window in _windows():
        behaviour = _send(window, b"collectionBehavior", returns=ctypes.c_ulong)
        wanted = (behaviour & ~CONFLICTING) | WANTED
        if behaviour != wanted:
            _post(window, b"setCollectionBehavior:", (ctypes.c_ulong, wanted))
