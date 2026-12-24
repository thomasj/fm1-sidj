# SPDX-License-Identifier: GPL-3.0-only
"""Wait until CoreMIDI accepts a new client, before python-rtmidi makes one.

When MIDI tools start one after another, macOS can refuse the next client for a moment
(MIDIClientCreate returns an error, often -304), and a process that was refused stays refused.
RtMidi then throws from code that may not throw, and Python aborts with a crash report instead
of an error. This asks CoreMIDI first, through ctypes, and when it refuses, starts the tool again
as a new process (a few times, half a second apart). Does nothing on other systems."""

import ctypes
import ctypes.util
import os
import sys
import time


def wait(tries=6):
    if sys.platform != "darwin":
        return
    try:
        cm = ctypes.CDLL(ctypes.util.find_library("CoreMIDI"))
        cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
    except OSError:
        return
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    cm.MIDIClientCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.POINTER(ctypes.c_uint32)]
    cm.MIDIClientCreate.restype = ctypes.c_int32
    cm.MIDIClientDispose.argtypes = [ctypes.c_uint32]
    name = cf.CFStringCreateWithCString(None, b"probe", 0x08000100)    # UTF-8
    client = ctypes.c_uint32(0)
    err = cm.MIDIClientCreate(name, None, None, ctypes.byref(client))
    cf.CFRelease(name)
    if err == 0:
        cm.MIDIClientDispose(client)
        os.environ.pop("COREMIDI_RETRY", None)
        return
    n = int(os.environ.get("COREMIDI_RETRY", "0")) + 1
    if n < tries:
        os.environ["COREMIDI_RETRY"] = str(n)
        sys.stdout.flush()
        sys.stderr.flush()
        time.sleep(0.5)
        os.execv(sys.executable, [sys.executable] + sys.argv)
    raise SystemExit(f"CoreMIDI refuses new clients (error {err}). Wait a moment and try again; "
                     f"if it persists, restart the Mac's MIDI server (Audio MIDI Setup) or log out.")
