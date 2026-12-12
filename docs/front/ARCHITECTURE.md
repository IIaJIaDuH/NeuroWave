# Frontend architecture
Принято: Python 3.10+, PySide6 Qt Widgets, QSS, QPainter/SVG; Qt extras [ui], headless без Qt. mpv отдельный процесс, JSON IPC, lavfi; без Electron, полной миграции QML или второго движка. QQuickWidget только после замеров и ADR.
```mermaid
flowchart TD
 UI[Qt Widgets] --> VM[PlayerViewModel / UiState]
 VM --> D[CommandDispatcher]
 D --> P[PlayerService]
 P --> A[MusicAdapter]
 P --> M[mpv / DSP]
 P --> S[SQLite / settings]
 P --> E[Event queue]
 D --> E
 E --> VM
 VM --> UI
 M -. isolated PCM .-> W[Analysis worker]
 W -. bounded MotionSignal .-> V[Optional visualizer]
```
Сеть, IPC и дисковые операции вне GUI; snapshots без блокирующего I/O (проверить текущий код, включая outputs()). Использовать одну очередь мутаций, generation, command result/error; никаких Qt-вызовов из worker. События и снимки immutable по возможности. Не обращаться к SQLite/токенам/API из виджета. Обложки и поиск отдельные bounded workers, debounce, cache limits, stale result discard. Не ждать dispatcher.result() в GUI.
Предлагаемая структура (не миграция сейчас):
```
ui/
  app.py, viewmodel.py, navigation.py
  theme/{tokens.py,deep_space.qss,monochrome.qss,high_contrast.qss}
  state/{playback,navigation,preferences}.py
  components/{sidebar,topbar,player_bar,track_row,album_card,seek_slider,volume_slider,status_bar,error_banner}.py
  pages/{home,wave,search,library,playlists,queue,now_playing,lyrics,sound_lab,usb_mixtape,franky,settings,diagnostics}.py
  windows/{mini_player,fullscreen}.py
  visualizer/{spectrum,waveform,franky_motion}.py
  assets/{icons,illustrations,franky}/
```
Franky: read-only events → rules/taste → cooldown/dedup → reaction DTO → UI; optional LLM/TTS isolated, opt-in, timeout, no secrets, no mutations. 
Motion: per-app isolated PCM only, ring buffer 0.3–1s, RMS/low-band/onset/confidence/timestamp/generation, 30fps (max 60), attack/decay smoothing. Never global monitor; no PCM storage/network. Idle, pause/stop/mute, seek/change, minimize, low-power and error → stop or neutral. No false beat sync. See [BEAT-ANIMATION-SPEC](../brand/BEAT-ANIMATION-SPEC.md).
Resource targets: PSS tree ≤200MB, UI budget ≤80MB (hypotheses ADR), refresh 200ms, no hidden visualizer work, no required GPU/LLM. Measure actual PSS, CPU, frame times and startup before/after on Mint.
