# DJ Franky — rig source artwork

**Status: source artwork prepared; PNG import pending.** The ten original RGBA PNGs are in the separately delivered NeuroWave_Franky_Rig_sources.zip. This directory currently contains the inventory and import instructions, not the binary artwork. The master is a derivative, not a replacement for the approved November canon.

| File | Purpose |
|---|---|
| master.png | Reference bust and static fallback |
| torso.png | Hoodie, chain, torso |
| head-base.png | Head, neck, stitches, bolts |
| hair.png | Pompadour |
| visor.png | Visor with baked-in equalizer |
| headphones-components.png | Headband and separate left/right cups |
| eyes-sheet.png | 3 columns × 2 rows: neutral, narrowed, blink, viewer-left wink, viewer-right wink, surprise |
| mouth-sheet.png | 4 columns × 2 rows: smirk, grin, smile, laugh, small O, grimace, speech A, speech O |
| fx-sheet.png | Waveform, rings, EQ, accents |
| rig-guide.png | Illustrative assembly diagram, not calibrated coordinates |

All files are independently generated artwork. Sprite registration, transparency of visor lenses, seams, layer ordering, neck pivot and expression alignment require actual compositing and QA. No production-ready rig claimed. Do not treat guide labels as verified geometry. Head group should inherit a common neck pivot, while torso remains stationary. Audio-reactive light must use real analysis when available; otherwise static fallback.

## Import
Extract the delivered ZIP into the root of a clean checkout of branch front. Verify `sha256sum -c assets/brand/franky/rig/SHA256SUMS`, then commit the source directory and push normally. Do not force push or modify main. See manifest.json for expected dimensions and hashes.
