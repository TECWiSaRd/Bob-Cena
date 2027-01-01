#!/usr/bin/env python3
"""Make printable tags for Bob: room tags (manual 19), and route tags for self-driving (manual 37).

    .venv/bin/python tag_tools.py make 1=Kitchen "2=Living Room" 3=Bedroom
    .venv/bin/python tag_tools.py make 1=Kitchen --cm 8 --family tag36h11 --out tags
    .venv/bin/python tag_tools.py route 100 101 102 103

Each tag is saved as a PNG sized for US Letter paper at 300 dpi (print at 100% / "actual size", not "fit to page").
Then put the room names in config.toml, for example:  tags = { 1 = "Kitchen", 2 = "Living Room" }
"""
from __future__ import annotations

import argparse
import re
import struct
import sys
import zlib
from pathlib import Path

DPI = 300
ROUTE_CM = 15.0                          # [selfdrive] tag_cm
PAGE = (int(8.5 * DPI), int(11 * DPI))   # width, height in pixels


def make_tag_image(cv2, np, family: str, ident: int, label: str, cm: float, where: str = "Stick it flat, low on the wall near the door, inside the room."):
    from tags import FAMILIES
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, FAMILIES[family]))
    side = int(round(cm / 2.54 * DPI))
    if hasattr(cv2.aruco, "generateImageMarker"):
        marker = cv2.aruco.generateImageMarker(dictionary, ident, side)
    else:
        marker = cv2.aruco.drawMarker(dictionary, ident, side)
    page = np.full((PAGE[1], PAGE[0]), 255, np.uint8)
    x, y = (PAGE[0] - side) // 2, 500
    page[y:y + side, x:x + side] = marker          # the page is white, so the tag has a wide white margin around it
    for i, (text, scale, thick) in enumerate(((label, 2.6, 6),
                                              (f"{cm:g} cm ({cm / 2.54:.1f} in) square. Print at actual size.", 1.4, 3),
                                              (where, 1.2, 2))):
        w = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick)[0][0]
        cv2.putText(page, text, (max(20, (PAGE[0] - w) // 2), y + side + 200 + i * 130),
                    cv2.FONT_HERSHEY_SIMPLEX, scale, 0, thick, cv2.LINE_AA)
    return page


def save(cv2, path: Path, page) -> None:
    """A PNG that says how large it is on paper: without that, "actual size" means something else in every program."""
    data = cv2.imencode(".png", page, [cv2.IMWRITE_PNG_COMPRESSION, 9])[1].tobytes()
    per_metre = round(DPI / 0.0254)
    size = b"pHYs" + struct.pack(">IIB", per_metre, per_metre, 1)
    first = 8 + 25                       # (the signature and the header chunk)
    path.write_bytes(data[:first] + struct.pack(">I", 9) + size + struct.pack(">I", zlib.crc32(size)) + data[first:])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["make", "route"])
    ap.add_argument("tags", nargs="+", help='make: NUMBER=Room name, for example 1=Kitchen; route: numbers from 100 up')
    ap.add_argument("--cm", type=float, help="side length of the printed tag in cm (default 10, and 15 for route tags)")
    ap.add_argument("--family", default="tag36h11", choices=["tag36h11", "tag25h9", "aruco4x4_50"])
    ap.add_argument("--out", default="tags", help="folder for the PNG files")
    args = ap.parse_args(argv)
    try:
        import cv2
        import numpy as np
        cv2.aruco
    except (ImportError, AttributeError):
        print("This needs OpenCV with the aruco module: run it on the Pi with  .venv/bin/python tag_tools.py ...")
        return 1
    from driver.marks import FIRST
    out, route = Path(args.out), args.command == "route"
    most = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11).bytesList.shape[0] - 1
    if route and (args.family != "tag36h11" or not all(s.isdigit() and FIRST <= int(s) <= most for s in args.tags)):
        print(f"Route tags are of the family tag36h11 and have numbers from {FIRST} to {most}, for example: route 100 101 102")
        return 1
    if not route and any(s.partition("=")[0].isdigit() and int(s.partition("=")[0]) >= FIRST for s in args.tags):
        print(f"Numbers from {FIRST} up are for route tags (manual 37): give rooms lower ones.")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    for ident in map(int, args.tags if route else ()):
        path = out / f"route-tag-{ident}.png"
        save(cv2, path, make_tag_image(cv2, np, args.family, ident, f"Route tag {ident}", args.cm or ROUTE_CM, "Stick it flat, as high as Bob's camera, and don't move it."))
        print(f"wrote {path}")
    if route:
        print("Print at 100% (actual size), put them up along the way, and then record the drive (manual 37)."
              + ("" if not args.cm or args.cm == ROUTE_CM else f" In config.local.toml under [selfdrive]:  tag_cm = {args.cm:g}"))
        return 0
    for spec in args.tags:
        num, _, room = spec.partition("=")
        if not num.isdigit() or not room.strip():
            print(f"'{spec}' should look like 1=Kitchen")
            return 1
        path = out / f"tag-{num}-{re.sub(r'[^a-z0-9]+', '-', room.lower()).strip('-')}.png"
        save(cv2, path, make_tag_image(cv2, np, args.family, int(num), f"Room tag {num}: {room.strip()}", args.cm or 10.0))
        print(f"wrote {path}")
    print("Print at 100% (actual size). Then in config.toml under [home]:  tags = { "
          + ", ".join(f'{s.partition("=")[0]} = "{s.partition("=")[2]}"' for s in args.tags) + " }")
    return 0


if __name__ == "__main__":
    sys.exit(main())
