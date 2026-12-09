# Personal Memory promo

The current **motion revision** is documented in [`studio-motion-2026/README.md`](studio-motion-2026/README.md): 73.4 seconds, 1920×1080, continuous typing/click/reveal sequences, editing-to-preview camera moves, resume before/after, and full-screen 3D PPT gallery/figure focus/page wall. It uses current app UI and actual renderer outputs with synthetic data. Finished file: `personal-memory-product-film-motion-2026.mp4`; export with `node frontend/promo/studio-motion-2026/render.cjs --qa --export`, then verify with its `verify.cjs`. Editable ZIP: `dist/promo/PersonalMemory-MotionFilm-2026-editable.zip`.

The first cream/orange **2026 product film** remains in [`studio-2026/README.md`](studio-2026/README.md): 60 seconds, beat-synced clicks and perspective windows; finished file `personal-memory-product-film-2026.mp4`. The older cuts below remain separate.

Three editable cuts share `three-orbit.js`, the existing `3-strikes.mp3`, and the local rendering libraries:

| Cut | Editable source | Beat grid | Finished MP4 |
| --- | --- | --- | --- |
| 30 seconds | `promo.html` + `promo.js` | `beats.json` | `personal-memory-promo.mp4` |
| 60 seconds | `promo-60.html` + `promo-60.js` | `beats-60.json` | `personal-memory-promo-60s.mp4` |
| 60 seconds · cinematic v2 | `promo-v2.html` + `promo-v2.js` | `beats-60.json` | `personal-memory-promo-60s-v2.mp4` |

For posting, use `personal-memory-promo-60s-public.mp4`, a verified copy of the Chinese, privacy-safe v2 export. The earlier 30 and 60 second cuts are retained as historical versions and still contain specific award examples.

The first two cuts are 1280 × 720; v2 exports at 1920 × 1080. All cuts are 30 fps, H.264/AAC. Both 60 second cuts use a continuous part of the same song, starting at 24.961 seconds. V2 uses a graphite/cyan/violet film world, procedural motion graphics, and the ThreeUI-derived orbital sphere only in the opening and ending. Its product windows mirror the real app's Chat, Library, Import, entry form, draft review, and attachment drawer using synthetic demo content. The v2 cut is intended for public promotion: all visible copy is Chinese except familiar file format abbreviations, with generic project notes and file names, no specific awards, school, personal timeline, or real archive counts, and an `演示数据` label on app windows. The earlier MP4s and sources stay independent.

## Preview and export

Open an HTML file through a local HTTP server. Add `?t=12.5` to inspect an exact frame, or click the play button for playback with music.

To review keyframes and export the final MP4:

```powershell
$env:FFMPEG_BIN = 'C:\path\to\ffmpeg.exe'
node frontend/promo/render.cjs --qa --export
node frontend/promo/render.cjs --qa --export --long
node frontend/promo/render.cjs --qa --export --v2
```

The script needs Playwright Core and Edge/Chrome (`CHROME_BIN` can select a browser). `--qa` writes keyframes to the system temp folder. `--export` uses WebCodecs to render 900 or 1800 frames, then ffmpeg adds the song from the selected beat grid's `window_start`. Both 60 second cuts fade their picture and music at the end. The 3D canvas is composited separately before the DOM layer because SVG `foreignObject` cannot capture WebGL. The intermediate silent MP4 is removed after a successful export.

The adapted orbital scene comes from [ThreeUI's OrbitalSphereBackground](https://github.com/MengTo/threeui/blob/main/src/shaders/orbital-sphere/orbitalSphereRenderer.ts); its MIT notice is in `THREEUI-LICENSE.txt`. Local Three.js and mp4-muxer copies have their licenses beside them.
