<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
<!-- SPDX-FileCopyrightText: 2026 Nimmo Smith Technologies Limited -->
# CANARY sample data

Recordings made with a CANARY® instrument, for trying CANARY-explorer, PyOPIA and other software on real holograms. Each frame is a 1280 x 720,
8-bit, uncompressed TIFF as the instrument wrote it; the metadata (ImageDescription) holds the settings, sensor readings and a SHA-256 of the
pixels and metadata. **The files are exactly as recorded and are not edited**: a frame whose metadata is changed fails its own check. Where a value
in the metadata needs changing to get a good result, the section below says what to change in the viewer.

All of the data is released under **CC-BY-SA-4.0** (see `LICENSE.txt`). Suggested credit: "CANARY sample data, Nimmo Smith Technologies Limited,
CC BY-SA 4.0". The licence covers the data only, not the CANARY name or marks.

| File | What it is | Frames |
|---|---|---|
| `frame_20261116T010837_063ms_000000.tiff` | Whisker in air, in focus at 7.25 mm | 1 |
| `frame_20261116T011056_001ms_000000.tiff` | Whisker in air, in focus at 47.0 mm | 1 |
| `20261129T213536.zip` | Aqua Dragons, run 1 (no path length or offset recorded) | 36 |
| `20261204T075038.zip` | Aqua Dragons, run 3 | 10 |
| `20261207T131615.zip` | Field Test 3: **good** | 204 |
| `20261207T130911.zip` | Field Test 2: **ugly** | 170 |
| `20261207T114643.zip` | Field Test 1: **bad** | 232 |

`SHA256SUMS` lists a checksum of each file (`sha256sum -c SHA256SUMS`). `verify_frames.py` in the CANARY repository (`src/canary/tools/`) checks every
frame against its own recorded hash, inside zips too. Each zip holds one run: a folder named for the start time of the run (UTC), its frames and its
`events.log`. The metadata and logs include the instrument's system ID and the station names.

## Using the data in CANARY-explorer

- **Zips:** *Add runs* in the web edition, or choose the folder of unpacked runs in the program. A zip is read in place and is not unpacked.
- **The TIFF files:** add them as frames (*Add runs*), or put them in a folder.
- In the viewer the *Background* menu offers *local (nearest frames)*, and the offset is in *Reconstruction settings*.
- Explore is a preview: values are relative and not for measurement. Results for analysis come from PyOPIA.

## The whisker frames

A cat's whisker held in the sample volume of the instrument in air, with the collimator of the fibre test jig. Station ID `Demo`. Refractive index 1
is recorded, so the viewer sets 1.0 by itself. No offset is recorded, so the viewer uses 0 mm. The whisker is sharpest at 7.25 mm and 47.0 mm from the start of the
sample volume (in air), in agreement with calliper measurements. Laser 60 % current, 0.2 us pulse; exposure 100 us; gain 0. Each file is frame 0 of a
short run at 1 Hz. Recorded 16 November 2026.

## Aqua Dragons

Two short runs recorded at 5 Hz with the live camera of the instrument, station ID `Aqua Dragons` (live *Artemia salina* in a tank).

- **Run 1** (29 November 2026, 36 frames in 7.9 s): refractive index 1.33. No path length or offset is recorded, so the viewer uses its defaults
  (50 mm path, offset 0 mm), which do not describe this setup. The depth is therefore only roughly right; set the offset by eye.
- **Run 3** (4 December 2026, 10 frames in 2.0 s): path length 50 mm, offset 13.05 mm recorded, refractive index 1.33. Recorded automatically when a
  large dark object entered the view. The recorded offset has not been checked against this run; if objects will not focus, try reducing it as for the field runs.

## Field tests

Three runs in the sea on 7 December 2026 at 1 Hz, with the instrument on its own, station IDs `East Quantocks Head` (Test 1) and `St Audries Bay`
(Tests 2 and 3). Refractive index 1.33, laser 60 % current, 0.32 us pulse, exposure 100 us, gain 0. The conditions were not good, which is why they are
useful: they show what poor data looks like and how far the preview can still be used.

**What to change in the viewer for all three**

1. **Offset.** `offset_mm=13.05` is recorded in the frames, and particles that are clearly present come into focus only after the offset is reduced
   to about **11 mm**. Set the offset to 11 in *Reconstruction settings*. The frames keep the recorded value, because changing it would break their checksums.
2. **Background.** Use **local (nearest frames)**. In every run the instrument was out of the water at the start and the end, and those frames are
   saturated and bright (mean grey level about 225, against about 155 in the water for Tests 1 and 2 and about 135 for Test 3). A background made
   from the whole run mixes in air and water frames; the local background uses only the frames around the one shown.

| Run | Rating | Path | Frames | Out-of-water frames (start and end) | Notes |
|---|---|---|---|---|---|
| Field Test 3 (`20261207T131615`) | good | 25 mm | 204 | 128 | The short path keeps particles resolved and the image clear. |
| Field Test 2 (`20261207T130911`) | ugly | 50 mm | 170 | 72 | The long path, and Schlieren (refractive-index variations in the water) are visible in the frames. |
| Field Test 1 (`20261207T114643`) | bad | 50 mm | 232 | 69 | The long path with a lot of fine clay particles that are not resolved, which degrades the image. |

The counts are frames with a mean grey level of 200 or more. Pressure and temperature at the start of each run are in `events.log`.

## Reporting problems

Issues and questions: the CANARY-explorer repository, <https://github.com/nimmo-smith-technologies/CANARY-explorer>.
