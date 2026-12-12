"""Модули CLI NeuroWave.

Команды разложены по модулям; `neurowave.cli` остаётся тонким фасадом
(`main`, диспетчер, сигналы, реэкспорт имён):

- `parser` — дерево аргументов argparse (только stdlib);
- `context` — `Context`, сборка провайдера и хранилища, проверки токена и
  возможностей;
- `render` — общий вывод: консольный слушатель плеера, карточка аккаунта;
- `account` — login, logout, me;
- `catalog` — search, library, playlists, like, unlike;
- `remote` — devices, connect, remote (Spotify Connect);
- `sound` — output, sound;
- `playback` — status, wave, play, playlist, app, tray и сессия воспроизведения;
- `system` — providers, cache;
- `doctor` — диагностика окружения.

Направление импортов: `parser`, `context`, `render` ← команды ← `neurowave.cli`.
Модули команд никогда не импортируют `neurowave.cli`.
"""
