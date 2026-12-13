# dji-log-tagger

Label DJI footage by colour profile (**D-Log2 / D-Log / D-Log M**) and camera inside **DaVinci Resolve**, so you always know which LUT or colour space transform each clip needs.

## The problem

DJI cameras record the colour profile in places Resolve doesn't look:

- The **Osmo Pocket 4P** writes it to a private MP4 tag (`com.dji.camera.ColorGammaSxS`). Resolve ignores it: the Metadata panel is empty and D-Log and D-Log2 clips look identical.
- The files' colour fields claim **BT.709** even when the footage is log, so Resolve sets *Input Color Space* to **Rec.709** for every clip.
- DJI **drones** (Air 3S, Avata 2, ...) don't record the profile in readable form at all.

D-Log2 uses a different curve and gamut (D-Gamut2) from D-Log, so applying the wrong LUT gives the wrong result, and on a mixed timeline you can't tell clips apart by eye.

## What it does

`dji_log_tagger.py` reads each clip's DJI metadata and writes it into standard Resolve metadata fields you can sort, filter and build Smart Bins on.

- **Pure Python 3, no dependencies.** It doesn't need ffmpeg or ExifTool.
- **Never modifies your video files.** Tags live in your Resolve project, not in the media.
- **Fast:** it reads only the MP4 header (`moov` box). Hundreds of clips take under a second, whatever the file size.

### Supported cameras

| Camera | Profile | Also read | How |
|---|---|---|---|
| Osmo Pocket 4P | D-Log2 / D-Log | lens, ISO, white balance, serial | Read exactly from `com.dji.camera.*` tags |
| Air 3S | D-Log M | model, bit depth | **Assumed** (see below) |
| Avata 2 | D-Log M | model, bit depth, EIS / FOV | **Assumed** (see below) |
| Other DJI | D-Log M / Normal 8-bit | model, bit depth | **Assumed** |

**About "assumed":** drones don't record the colour profile, so the script uses the bit depth instead. DJI log modes are always 10-bit, so:

- **8-bit** clips are labelled `Normal 8-bit`.
- **10-bit** clips get the profile set in `DRONE_PROFILE_DEFAULTS` (default `D-Log M`).

Assumed profiles are marked as assumed in the Description field. If you shoot HLG or 10-bit Normal on a drone, edit the defaults at the top of the script.

## Fields written

| Resolve field | Example |
|---|---|
| Keywords | `D-Log2, DJI OsmoPocket4P, 20mm F2` |
| Comments | `D-Log2` |
| Description | `D-Log2 \| DJI OsmoPocket4P \| 20mm F2 \| ISO 400 \| 5600K \| 10-bit` |
| Camera Type | `DJI OsmoPocket4P` |
| Lens Type | `20mm F2` |
| ISO | `400` |
| White Point (Kelvin) | `5600` |
| Camera Serial # | *(camera serial)* |
| Clip color *(in-Resolve mode only)* | Orange = D-Log2 · Blue = D-Log · Teal = D-Log M · Tan = Normal 8-bit |

## Usage

### Option 1: command line → CSV → Resolve import

```bash
python3 dji_log_tagger.py "/path/to/footage"              # one folder
python3 dji_log_tagger.py "/path/to/footage" --recursive  # include subfolders
python3 dji_log_tagger.py "/path/to/footage" out.csv      # custom CSV path
```

This prints a summary and writes `dji_log_metadata.csv` into the footage folder:

```
DJI_20260101115356_0031_D.MP4        D-Log M       DJI Avata2
DJI_20261101074421_0002_D.MP4        D-Log M       DJI Air3s
DJI_20261212204658_0076_D.MP4        D-Log2        DJI OsmoPocket4P   20mm F2
DJI_20261212204706_0077_D.MP4        D-Log         DJI OsmoPocket4P   60mm F1.8

4 clips: D-Log=1, D-Log M=2, D-Log2=1
```

Then in Resolve:

1. Import the clips and select them in the Media Pool.
2. Go to **File → Import Metadata To → Media Pool** and choose the CSV.
3. Match on **File name**. Add **Clip directory** too if file names repeat across cards.

Once imported, you can delete the CSV. Keep it only if you'll import the same clips into another project.

### Option 2: run inside Resolve (clip colours included)

1. Copy `dji_log_tagger.py` to the Resolve scripts folder:
   - **macOS:** `~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Edit/`
   - **Windows:** `%APPDATA%\Blackmagic Design\DaVinci Resolve\Support\Fusion\Scripts\Edit\`
   - **Linux:** `~/.local/share/DaVinciResolve/Fusion/Scripts/Edit/`
2. In the Media Pool, select clips, or select nothing to tag the whole current bin.
3. Run **Workspace → Scripts → dji_log_tagger**.

Progress appears in **Workspace → Console**.

> Resolve won't accept metadata changes while it's rendering. Run the script when the render queue is idle.

## Using the tags in Resolve

- **Smart Bins:** add a Smart Bin with the rule *Keywords contains D-Log2*, plus one for each profile.
- **Grade by group:** filter by clip colour on the Color page, select all clips of one profile and apply the matching DJI LUT or CST in one go.
- **Colour management:** set *Input Color Space / Gamma* per group instead of trusting Resolve's automatic Rec.709 guess.
- **Render naming:** use profile-aware names, e.g. a custom filename of `%Comments_%Clip Name`.

## Notes and limitations

- Tags are stored in the **Resolve project**. Re-run the script, or re-import the CSV, for each new project.
- Drone profiles are an assumption based on bit depth, not a reading from the file (see above).
- Drone clips don't expose lens, ISO or white balance in a readable form, so those fields stay blank.
- Like most drone footage, DJI drone files embed per-frame GPS location. The script doesn't read or write it, but keep it in mind before sharing original files.
- Tested with Osmo Pocket 4P (firmware v01.03.x), Air 3S and Avata 2 footage on DaVinci Resolve Studio 21.

## Adding another camera

- **Camera writes `com.dji.camera.ColorGammaSxS`:** it works automatically. Add the model code to `KNOWN_MODELS` for a friendly name.
- **Camera doesn't write it** (drones): add the encoder name (as printed in *Camera Type*) to `DRONE_PROFILE_DEFAULTS`.

## License

MIT, see [LICENSE](LICENSE).
