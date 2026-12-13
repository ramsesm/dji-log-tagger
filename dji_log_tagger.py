#!/usr/bin/env python3
"""
dji_log_tagger.py - sort mixed D-Log2 / D-Log footage (DJI Osmo Pocket 4P) in DaVinci Resolve.

Osmo Pocket 4P: the profile (D-Log / D-Log2) is read from a private MP4 tag
(com.dji.camera.ColorGammaSxS) that Resolve does not show, along with lens,
ISO, white balance and serial.
DJI drones (Air 3S, Avata 2, ...): they don't record the profile, so the
model is read and 10-bit clips are labelled with the profile set in
DRONE_PROFILE_DEFAULTS below (D-Log M); 8-bit clips are labelled
"Normal 8-bit". No extra software needed; video files are never modified.

TWO WAYS TO USE IT
------------------
1) From Terminal - writes a metadata CSV (your video files are never modified):

       python3 dji_log_tagger.py "/Volumes/Card/DCIM"
       python3 dji_log_tagger.py "/path/to/footage" --recursive

   Then in Resolve: select the clips in the Media Pool, then
   File > Import Metadata To > Media Pool, pick the CSV, match on
   "File name" (and "Clip directory" if names repeat across cards).

2) From inside Resolve - tags clips directly, with clip colours:
   Copy this file to
     ~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Edit/
   then select clips in the Media Pool (or select none to tag the whole
   current bin) and run Workspace > Scripts > dji_log_tagger.

What gets written
-----------------
  Keywords     profile, camera, lens  e.g. "D-Log2, DJI OsmoPocket4P, 20mm F2"
  Description  e.g. "D-Log2 | DJI OsmoPocket4P | 20mm F2 | ISO 400 | 5600K | 10-bit"
  Comments     the profile on its own (easy to filter/sort on)
  Camera Type, Lens Type, ISO, White Point (Kelvin), Camera Serial #
  Clip colour  (Resolve mode only) Orange = D-Log2, Blue = D-Log,
               Teal = D-Log M, Tan = Normal 8-bit
"""
import csv
import os
import struct
import sys

VIDEO_EXT = (".mp4", ".mov")
KNOWN_MODELS = {"PP-041": "DJI Osmo Pocket 4P"}
ILST_NAMES = {"\xa9too": "encoder", "\xa9cmt": "comment"}

# Cameras that record a profile tag (Osmo Pocket 4P) are read exactly.
# DJI drones don't record one, so 10-bit clips from these models get the
# profile below. Edit this if you shoot other modes (8-bit clips are always
# labelled "Normal 8-bit", since DJI log is 10-bit only).
DRONE_PROFILE_DEFAULTS = {
    "Air3s": "D-Log M",
    "Avata2": "D-Log M",
}
UNKNOWN_10BIT_PROFILE = "D-Log M"   # any other DJI camera without a tag

CLIP_COLORS = {"D-Log2": "Orange", "D-Log": "Blue", "D-Log M": "Teal", "Normal 8-bit": "Tan"}


# --------------------------------------------------------------------------
# MP4 reader: pulls the moov/meta (keys + ilst) "mdta" tags. Reads only the
# box headers and the moov box, so it is fast even on big files.
# --------------------------------------------------------------------------
def _boxes(f, start, end):
    pos = start
    while pos + 8 <= end:
        f.seek(pos)
        hdr = f.read(8)
        if len(hdr) < 8:
            return
        size, typ = struct.unpack(">I4s", hdr)
        hlen = 8
        if size == 1:
            size = struct.unpack(">Q", f.read(8))[0]
            hlen = 16
        elif size == 0:
            size = end - pos
        if size < hlen:
            return
        yield typ.decode("latin-1"), pos + hlen, pos + size
        pos += size


def _parse_meta(f, start, end):
    keys, values, named = [], {}, {}
    # 'meta' inside moov is normally NOT a full box, but some writers add the
    # 4-byte version/flags. Detect by checking for a plausible child box.
    f.seek(start + 4)
    if f.read(4) not in (b"hdlr", b"keys", b"ilst"):
        start += 4
    for typ, s, e in _boxes(f, start, end):
        if typ == "keys":
            f.seek(s + 4)
            count = struct.unpack(">I", f.read(4))[0]
            for _ in range(count):
                ksize = struct.unpack(">I", f.read(4))[0]
                f.read(4)  # namespace, usually 'mdta'
                keys.append(f.read(ksize - 8).decode("utf-8", "replace"))
        elif typ == "ilst":
            for ityp, isub, iend in _boxes(f, s, e):
                for dtyp, ds, de in _boxes(f, isub, iend):
                    if dtyp != "data" or de - ds > 4096:
                        continue  # skip cover art / thumbnails
                    f.seek(ds)
                    kind = struct.unpack(">I", f.read(4))[0] & 0xFFFFFF
                    f.read(4)  # locale
                    if kind != 1:  # 1 = UTF-8 text
                        continue
                    text = f.read(de - ds - 8).decode("utf-8", "replace").strip("\x00 ").strip()
                    if ityp in ILST_NAMES:  # classic iTunes-style item (drones)
                        named[ILST_NAMES[ityp]] = text
                    else:  # 'mdta' item, indexed into the keys list
                        values[struct.unpack(">I", ityp.encode("latin-1"))[0]] = text
    out = {keys[i - 1]: v for i, v in values.items() if 0 < i <= len(keys)}
    out.update(named)
    return out


def _video_bit_depth(f, start, end):
    """Bit depth of a video track, from its hvcC/avcC codec config."""
    def child(s, e, name):
        for t, a, b in _boxes(f, s, e):
            if t == name:
                return a, b
        return None
    box = (start, end)
    for name in ("mdia", "minf", "stbl", "stsd"):
        box = child(box[0], box[1], name)
        if not box:
            return None
    for entry, a, b in _boxes(f, box[0] + 8, box[1]):  # stsd: skip ver/flags + count
        cfg = None
        if entry in ("hvc1", "hev1"):
            cfg = child(a + 78, b, "hvcC")
            if cfg:
                f.seek(cfg[0] + 17)
                return (f.read(1)[0] & 0x07) + 8
        elif entry in ("avc1", "avc3"):
            cfg = child(a + 78, b, "avcC")
            if cfg:
                f.seek(cfg[0] + 1)
                return 10 if f.read(1)[0] in (110, 122, 244) else 8
    return None


def read_dji_tags(path):
    tags = {}
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        for typ, s, e in _boxes(f, 0, size):
            if typ == "moov":
                for t2, s2, e2 in _boxes(f, s, e):
                    if t2 == "trak" and "_bit_depth" not in tags:
                        depth = _video_bit_depth(f, s2, e2)
                        if depth:
                            tags["_bit_depth"] = depth
                    if t2 == "meta":
                        tags.update(_parse_meta(f, s2, e2))
                    elif t2 == "udta":
                        for t3, s3, e3 in _boxes(f, s2, e2):
                            if t3 == "meta":
                                tags.update(_parse_meta(f, s3, e3))
    return tags


def summarize(path):
    """Return a dict of Resolve metadata fields for one clip, or None."""
    try:
        t = read_dji_tags(path)
    except Exception as exc:  # unreadable / not an MP4
        print("  ! %s: %s" % (os.path.basename(path), exc), file=sys.stderr)
        return None
    model = t.get("encoder", "").strip()
    cam_code = t.get("com.dji.camera.CameraModel", "").strip()
    if not model and cam_code:
        model = KNOWN_MODELS.get(cam_code, "DJI " + cam_code)
    if not model.startswith("DJI") and not any(k.startswith("com.dji.") for k in t):
        return None  # not a DJI clip
    depth = t.get("_bit_depth")
    note = ""
    profile = t.get("com.dji.camera.ColorGammaSxS", "").strip()
    if not profile:
        # Drones (Air 3S, Avata 2, ...) don't write a readable profile tag.
        if depth == 8:
            profile = "Normal 8-bit"  # DJI log modes are always 10-bit
        else:
            assumed = next((v for k, v in DRONE_PROFILE_DEFAULTS.items() if k.lower() in model.lower()), None)
            profile = assumed or UNKNOWN_10BIT_PROFILE
            note = "assumed - camera doesn't tag the profile"
    lens = t.get("com.dji.camera.LensType", "").strip()
    iso = t.get("com.dji.camera.ExposureIndexAsa", "").strip()
    wb = t.get("com.dji.camera.WhiteBalanceKelvin", "").strip()
    extra = t.get("comment", "").strip().strip(";").replace(";", ", ")  # e.g. Avata "EIS:OFF;FOV:Normal;"
    desc = " | ".join(x for x in [
        profile + (" (%s)" % note if note else ""), model, lens,
        "ISO " + iso if iso else "", wb + "K" if wb else "",
        "%d-bit" % depth if depth else "", extra] if x)
    return {
        "Keywords": ", ".join(x for x in [profile, model, lens] if x),
        "Description": desc,
        "Comments": profile,
        "Camera Type": model,
        "Lens Type": lens,
        "ISO": iso,
        "White Point (Kelvin)": wb,
        "Camera Serial #": t.get("com.dji.camera.CameraSerialNumber", "").strip(),
        "_profile": profile,
    }


# --------------------------------------------------------------------------
# Mode 1: folder -> CSV
# --------------------------------------------------------------------------
def run_cli(argv):
    args = [a for a in argv if not a.startswith("--")]
    recursive = "--recursive" in argv or "-r" in argv
    if not args:
        print(__doc__)
        return 1
    folder = os.path.abspath(os.path.expanduser(args[0]))
    out = os.path.abspath(args[1]) if len(args) > 1 else os.path.join(folder, "dji_log_metadata.csv")

    files = []
    if recursive:
        for root, _, names in os.walk(folder):
            files += [os.path.join(root, n) for n in names]
    else:
        files = [os.path.join(folder, n) for n in os.listdir(folder)]
    files = sorted(p for p in files if p.lower().endswith(VIDEO_EXT) and not os.path.basename(p).startswith("._"))

    cols = ["File Name", "Clip Directory", "Keywords", "Description", "Comments",
            "Camera Type", "Lens Type", "ISO", "White Point (Kelvin)", "Camera Serial #"]
    rows, counts = [], {}
    for p in files:
        info = summarize(p)
        if not info:
            continue
        counts[info["_profile"]] = counts.get(info["_profile"], 0) + 1
        row = {"File Name": os.path.basename(p), "Clip Directory": os.path.dirname(p)}
        row.update({k: v for k, v in info.items() if not k.startswith("_")})
        rows.append(row)
        print("%-36s %-13s %-18s %s" % (row["File Name"], info["_profile"], info["Camera Type"], info["Lens Type"]))

    if not rows:
        print("No DJI clips found in", folder)
        return 1
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print("\n%d clips: %s" % (len(rows), ", ".join("%s=%d" % kv for kv in sorted(counts.items()))))
    print("CSV written to:", out)
    print("In Resolve: select clips > File > Import Metadata To > Media Pool")
    return 0


# --------------------------------------------------------------------------
# Mode 2: inside Resolve (Workspace > Scripts)
# --------------------------------------------------------------------------
def run_in_resolve(resolve):
    project = resolve.GetProjectManager().GetCurrentProject()
    mp = project.GetMediaPool()
    clips = mp.GetSelectedClips()
    clips = list(clips.values()) if isinstance(clips, dict) else list(clips or [])
    if not clips:
        clips = mp.GetCurrentFolder().GetClipList() or []
    tagged, skipped = 0, 0
    for c in clips:
        path = c.GetClipProperty("File Path")
        if not path or not path.lower().endswith(VIDEO_EXT) or not os.path.exists(path):
            skipped += 1
            continue
        info = summarize(path)
        if not info:
            skipped += 1
            continue
        for k, v in info.items():
            if not k.startswith("_") and v:
                c.SetMetadata(k, v)
        color = CLIP_COLORS.get(info["_profile"])
        if color:
            c.SetClipColor(color)
        tagged += 1
        print("%s -> %s" % (c.GetName(), info["Description"]))
    print("DJI log tagger: tagged %d clip(s), skipped %d." % (tagged, skipped))


def _get_resolve():
    r = globals().get("resolve")
    if r:
        return r
    try:
        return bmd.scriptapp("Resolve")  # noqa: F821  (defined inside Resolve)
    except Exception:
        return None


if __name__ == "__main__" and len(sys.argv) > 1:
    sys.exit(run_cli(sys.argv[1:]))
else:
    _r = _get_resolve()
    if _r:
        run_in_resolve(_r)
    elif __name__ == "__main__":
        print(__doc__)
