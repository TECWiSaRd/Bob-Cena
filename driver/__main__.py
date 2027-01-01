"""python -m driver get-models | pair ADDRESS | run | compare DRIVE [ROUTE] | check DRIVE      (manual 37)"""
from __future__ import annotations

import argparse
import json
import socket
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m driver", description="Suggests to Bob how to steer, with GNM or ViNT. It can't move him.")
    sub = ap.add_subparsers(dest="what", required=True)
    sub.add_parser("get-models", help="download GNM and ViNT")
    p = sub.add_parser("pair", help="connect this computer to Bob, once (type /pair driver on Bob for the code)")
    p.add_argument("address", help="Bob's address, like bob.local:8443 or his Tailscale address")
    p.add_argument("--name", default=socket.gethostname().split(".")[0])
    for name, text in (("run", "suggest, whenever Bob has it switched on"), ("compare", "see how Memory, GNM and ViNT would have driven a recorded drive")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--models", type=Path, default=Path(__file__).resolve().parent / "models")
        p.add_argument("--device", choices=("auto", "GPU", "CPU", "onnx"), default="auto")
        if name == "compare":
            p.add_argument("drive", type=Path)
            p.add_argument("route", type=Path, nargs="?")
            p.add_argument("--fov", type=float, help="for Memory: how many degrees Bob's camera sees from left to right (else the recording's notes)")
            p.add_argument("--least", type=float, help="for Memory: his lowest motor power, dc_min_duty (else the recording's notes)")
    p = sub.add_parser("check", help="is a recorded drive good enough to be a route for Memory?")
    p.add_argument("drive", type=Path)
    p.add_argument("--fov", type=float, help="how many degrees Bob's camera sees from left to right (else the recording's notes)")
    p.add_argument("--least", type=float, help="his lowest motor power, dc_min_duty (else the recording's notes)")
    p.add_argument("--tag-cm", type=float, default=15.0, help="the size of the route tags, if there are any (15; 0 = don't look for them)")
    p.add_argument("--json", action="store_true", help="the answer for a program (Bob uses it)")
    a = ap.parse_args(argv)
    if a.what == "check":
        from . import check, retrace, route
        if retrace.cv2 is not None:
            retrace.cv2.setNumThreads(1)          # (on Bob it has to leave room for everything else)
        try:
            known = route.notes(a.drive)
            found = check.check(a.drive, a.fov or known.get("fov_deg", route.FOV), known.get("least_power", route.LEAST) if a.least is None else a.least, a.tag_cm)
        except (OSError, ValueError) as e:
            print(e, file=sys.stderr)
            return 1
        print(json.dumps({**found, "text": check.words(found)}) if a.json else check.words(found))
        return 0
    from .link import Link, LinkError, split_address
    try:
        if a.what == "get-models":
            from .get_models import get
            get()
        elif a.what == "pair":
            link = Link(*split_address(a.address), timeout=15)
            reply = link.pair(input("The code Bob shows: "), a.name)
            link.save()
            print(f"Paired with {reply.get('name', 'Bob')}. Now: python -m driver run")
        else:
            from .models import NAMES, Model
            models = {}
            link = Link.load() if a.what == "run" else None
            for name in NAMES:
                print(f"getting {NAMES[name]} ready (the first time can take some minutes)...", flush=True)
                try:
                    models[name] = Model(name, a.models, a.device)
                except (FileNotFoundError, RuntimeError) as e:
                    if a.what == "run":
                        raise
                    print(f"{e}. Going on without it.")
            if a.what == "compare":
                from .compare import compare, table
                route = a.route or a.drive
                print(table([compare(a.drive, route, m, fov=a.fov, least=a.least) for m in ("memory", *models.values())],
                            a.drive.resolve() == route.resolve()))
            else:
                from .run import Driver
                Driver(link, models, say=lambda text: print(text, flush=True)).forever()
    except (LinkError, OSError, ValueError, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
