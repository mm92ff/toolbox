#!/usr/bin/python3
"""Transfer explicit files to a Windows guest through its existing SPICE agent."""

import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", required=True, help="SPICE URI from virsh domdisplay")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 3600:
        parser.error("timeout must be between 1 and 3600 seconds")
    paths = [p.resolve(strict=True) for p in args.files]
    if not all(p.is_file() for p in paths):
        parser.error("all inputs must be regular files")

    from host_session import claim
    import gi

    gi.require_version("SpiceClientGLib", "2.0")
    from gi.repository import SpiceClientGLib as S, GLib, GObject, Gio

    lock = claim(args.uri)
    session = S.Session()
    session.set_property("uri", args.uri)
    loop = GLib.MainLoop()
    state = {"started": False, "success": False}
    sources = [Gio.File.new_for_path(str(p)) for p in paths]

    def finish(channel, result, *_):
        try:
            state["success"] = bool(channel.file_copy_finish(result))
            print("Transfer completed:", state["success"], flush=True)
        except Exception as error:
            print("Transfer failed:", error, flush=True)
        loop.quit()

    def activate(channel):
        # The first agent-connected event can still have an empty capability mask.
        if (
            channel.get_property("agent-connected")
            and channel.get_property("agent-caps-0") & 32
            and not state["started"]
        ):
            state["started"] = True
            print("SPICE agent ready; transferring explicit files", flush=True)
            channel.file_copy_async(
                sources, Gio.FileCopyFlags.NONE, None, None, None, finish, None
            )

    def on_channel(_session, channel):
        if isinstance(channel, S.MainChannel):
            GObject.Object.connect(channel, "main-agent-update", activate)
            activate(channel)

    def timeout():
        print("Transfer timeout; completion is not confirmed", flush=True)
        loop.quit()
        return False

    GObject.Object.connect(session, "channel-new", on_channel)
    if not session.connect():
        lock.close()
        return 2
    GLib.timeout_add_seconds(args.timeout, timeout)
    try:
        loop.run()
    finally:
        session.disconnect()
        lock.close()
    return 0 if state["success"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
