# Delivery & acceptance
All stages proposed; stabilization-first, no runtime until gates passed. P0/P1 here are UI delivery priorities, not bug severity.
| Stage | Scope | Gate |
|---|---|---|
| UI-00 | approve tokens, layout, mockups, component states, asset rights | owner review |
| UI-01 | shell, sidebar/topbar, persistent transport, responsive | U-01, D-01/02/04/05/06 preserved — **done in code** ([plan](../plans/UI-01-shell.md)); real Mint/X11 smoke NOT RUN |
| UI-02 | home, wave, search, library, queue, playlists | provider capability, loading/error tests — **done in code** ([plan](../plans/UI-02-music-screens.md)); favorites/likes with service confirmation done in UI-02c ([plan](../plans/UI-02c-favorites.md)); real Mint/X11 smoke NOT RUN |
| UI-03 | Sound Lab polish | real DSP state, A/B, rollback — **done in code** ([plan](../plans/UI-03-soundlab.md)); measured FFT in UI-07; real Mint/X11 smoke NOT RUN |
| UI-04 | brand assets, static Franky, icon/tray | canonical checksum, small icon tests |
| UI-05 | Now Playing, mini, tray/MPRIS | one PlayerService, window tests — **done in code** ([plan](../plans/UI-05-nowplaying-mini-tray.md)); MPRIS default in app is owner's call; real tray/Mint smoke NOT RUN |
| UI-06 | USB wizard | no-clobber, dry-run, unplug/ENOSPC |
| UI-07 | isolated PCM/FFT + Franky motion | real signal, perf and latency |
| UI-08 | rules/persona, local taste, optional LLM/TTS | off by default, privacy, cooldown |
| UI-09 | polish/accessibility/packaging | real Mint smoke, licenses, regression — settings/diagnostics page **done in code** ([UI-09a](../plans/UI-09a-settings.md)); the rest NOT STARTED |

## Definition of Done per PR
- [ ] scope and exact base/head SHA documented; no unrelated changes.
- [ ] offline pytest, Python 3.10/3.11/3.12, Qt offscreen, mpv integration.
- [ ] real Mint/X11 smoke and Wayland only if available, explicit NOT RUN.
- [ ] 900×600, 1440×900, HiDPI 100/125/150/200, long titles, keyboard navigation, contrast.
- [ ] playing/pause/seek/next/stop, unknown duration, stale events, failed command, provider offline, device disconnect.
- [ ] no freezes or secret logs; D-02 invalid config survives unchanged; no orphan mpv/IPC after shutdown.
- [ ] PSS/CPU before/after, 30fps visualizer where relevant, hidden/minimized work stops.
- [ ] screenshots of only synthetic test window; sanitizer on publication, no user paths/tokens/IDs.
- [ ] code review + QA + owner merge approval.
Current context: main 1b0fb57 includes D-02; D-06 #38 and D-05 #39 pending integration in last reviewed state. Recheck before implementation. D-05 is dependent on D-06. Known P2 config unknown keys and doctor fallback, U-01 long title. No claim that roadmap features are shipped.
