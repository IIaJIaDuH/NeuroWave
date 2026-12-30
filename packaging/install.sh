#!/usr/bin/env bash
# Установка, обновление, откат и удаление NeuroWave для одного пользователя, без root.
#
#   packaging/install.sh [install]   # поставить или обновить из этого каталога исходников
#   packaging/install.sh rollback    # вернуть предыдущую версию
#   packaging/install.sh status      # какая версия активна и какие есть
#   packaging/install.sh uninstall   # убрать программу и ярлыки, данные не трогать
#
# Версии лежат в ${XDG_DATA_HOME:-~/.local/share}/neurowave-app/versions/, активную задаёт
# симлинк current, команду даёт ~/.local/bin/neurowave. Новая версия собирается и проверяется
# в своём каталоге, и только потом переключается симлинк.
set -euo pipefail

# Чужие пути Python не должны подменять устанавливаемый код.
unset PYTHONPATH PYTHONHOME

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd -P)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_ROOT="$DATA_HOME/neurowave-app"
VERSIONS="$APP_ROOT/versions"
BIN_DIR="$HOME/.local/bin"
BIN_LINK="$BIN_DIR/neurowave"
LAUNCH_TARGET="$APP_ROOT/current/venv/bin/neurowave"
MARKER=".neurowave-version" # каталог создан этим скриптом
COMPLETE=".complete"        # сборка прошла проверку
PENDING=""                  # недособранный каталог, убрать при любом выходе

say() { printf '%s\n' "$*"; }
warn() { printf 'Предупреждение: %s\n' "$*" >&2; }
die() {
  printf 'Ошибка: %s\n' "$*" >&2
  exit 1
}

# Единственное место с rm -rf: только наш каталог версии внутри versions/.
remove_version() {
  local dir="$1" name
  name="${dir#"$VERSIONS"/}"
  if [[ "$dir" != "$VERSIONS/$name" || -z "$name" || "$name" == */* || "$name" == .* ]] ||
    [ -L "$dir" ] || [ ! -f "$dir/$MARKER" ]; then
    warn "не удаляю $dir: это не каталог версии NeuroWave"
    return 0
  fi
  rm -rf -- "$dir"
}

cleanup() {
  local code=$?
  if [ -n "$PENDING" ] && [ -d "$PENDING" ]; then
    remove_version "$PENDING"
    printf 'Новая версия не установлена, прежняя не тронута.\n' >&2
  fi
  exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Имя версии, на которую указывает симлинк current или previous.
linked_name() {
  local target
  target="$(readlink "$APP_ROOT/$1" 2>/dev/null)" || return 0
  if [ -d "$APP_ROOT/$target" ]; then
    printf '%s' "${target#versions/}"
  fi
}

# Атомарная замена симлинка: rename поверх старого.
switch_link() {
  local target="$1" link="$2"
  ln -sfn -- "$target" "$link.new.$$"
  mv -Tf -- "$link.new.$$" "$link"
}

# PID процессов, запущенных интерпретатором из указанного каталога.
pids_using() {
  local prefix="$1" file first
  for file in /proc/[0-9]*/cmdline; do
    first=""
    { IFS= read -r -d '' first <"$file"; } 2>/dev/null || true
    if [[ "$first" == "$prefix"/* ]]; then
      file="${file%/cmdline}"
      printf '%s ' "${file#/proc/}"
    fi
  done
}

lock() {
  mkdir -p "$VERSIONS"
  if command -v flock >/dev/null 2>&1; then
    exec 9>"$APP_ROOT/.lock"
    flock -n 9 || die "уже идёт другая установка или удаление NeuroWave"
  fi
}

check_bin_link() {
  if [ -e "$BIN_LINK" ] || [ -L "$BIN_LINK" ]; then
    if [ ! -L "$BIN_LINK" ] || [ "$(readlink "$BIN_LINK")" != "$LAUNCH_TARGET" ]; then
      die "$BIN_LINK уже есть и создан не этим установщиком. Переименуйте или удалите его и повторите."
    fi
  fi
}

HAVE_CXX=0
check_system() {
  local required=() optional=()
  if ! command -v python3 >/dev/null 2>&1; then
    required+=(python3 python3-venv)
  else
    python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
      die "нужен Python 3.10 или новее, найден $(python3 -I -V 2>&1)"
    python3 -I -c 'import ensurepip, venv' >/dev/null 2>&1 || required+=(python3-venv)
  fi
  command -v mpv >/dev/null 2>&1 || required+=(mpv)
  # Без неё Qt 6.5+ не открывает окно в X11, а проверка offscreen этого не видит.
  if command -v ldconfig >/dev/null 2>&1 && ! ldconfig -p 2>/dev/null | grep -q 'libxcb-cursor\.so'; then
    optional+=(libxcb-cursor0)
    warn "нет libxcb-cursor0: окно может не открыться в X11"
  fi

  if command -v "${CXX:-g++}" >/dev/null 2>&1; then
    HAVE_CXX=1
  else
    optional+=(g++)
    warn "нет компилятора C++: вместо анимации Франки будет неподвижный портрет"
  fi
  if ! { command -v pw-dump && command -v pw-cat; } >/dev/null 2>&1 &&
    ! { command -v pactl && command -v parec; } >/dev/null 2>&1; then
    optional+=(pipewire-bin)
    warn "нет pipewire-bin (или pulseaudio-utils): Франки не сможет двигаться под музыку"
  fi

  # pactl показывает тип выходов и замечает, что наушники отключились.
  if ! command -v pactl >/dev/null 2>&1; then
    optional+=(pulseaudio-utils)
    warn "нет pactl: музыка не встанет на паузу, когда отключатся наушники"
  fi

  if [ $((${#required[@]} + ${#optional[@]})) -gt 0 ]; then
    say "Недостающие пакеты ставятся одной командой:"
    say "  sudo apt install ${required[*]}${required[*]:+ }${optional[*]}"
  fi
  [ ${#required[@]} -eq 0 ] || die "без пакетов ${required[*]} установка невозможна"
}

has_renderer() {
  [ -n "$(find "$1/venv/lib" -name franky-render -type f 2>/dev/null)" ]
}

build_renderer() {
  "$1/venv/bin/python" -I -m neurowave.franky.build >/dev/null
}

# Проверка собранной версии. Настоящие настройки, база и хранилище паролей не трогаются.
verify() {
  local dir="$1" out code=0 home
  "$dir/venv/bin/neurowave" --version >/dev/null || return 1

  QT_QPA_PLATFORM=offscreen "$dir/venv/bin/python" -I -c '
import importlib, pkgutil
from PySide6.QtWidgets import QApplication
import neurowave.ui
app = QApplication([])
for module in pkgutil.walk_packages(neurowave.ui.__path__, "neurowave.ui."):
    importlib.import_module(module.name)
' || return 1

  home="$dir/check-home"
  out="$(NEUROWAVE_HOME="$home" NEUROWAVE_KEYRING=off "$dir/venv/bin/neurowave" doctor 2>&1)" || code=$?
  rm -f -- "$home/state/neurowave.log"
  rmdir -- "$home/state" "$home/config" "$home/data" "$home/cache" "$home" 2>/dev/null || true
  # 0 и 1 - обычный ответ doctor (например, нет входа или сети). Необработанное
  # исключение тоже даёт 1, поэтому смотрим и на текст.
  if [ "$code" -gt 1 ] || [[ "$out" == *Traceback* || "$out" == *"внутренней ошибки"* ]]; then
    printf '%s\n' "$out" >&2
    return 1
  fi
}

install_shortcut() {
  if ! { cp -f -- "$SCRIPT_DIR/neurowave.svg" "$APP_ROOT/neurowave.svg" &&
    NEUROWAVE_LAUNCHER="$BIN_LINK" NEUROWAVE_ICON="$APP_ROOT/neurowave.svg" \
      bash "$SCRIPT_DIR/install-desktop.sh"; }; then
    warn "программа установлена, но ярлык создать не удалось"
  fi
}

prune() {
  local dir name current previous
  current="$(linked_name current)"
  previous="$(linked_name previous)"
  for dir in "$VERSIONS"/*; do
    [ -d "$dir" ] || continue
    name="${dir##*/}"
    [ "$name" != "$current" ] && [ "$name" != "$previous" ] || continue
    if [ -n "$(pids_using "$dir")" ]; then
      say "Версия $name ещё запущена, удалю при следующей установке."
      continue
    fi
    remove_version "$dir"
  done
}

cmd_install() {
  [ -f "$PROJECT_DIR/pyproject.toml" ] && [ -d "$PROJECT_DIR/src/neurowave" ] ||
    die "рядом нет исходников NeuroWave: $PROJECT_DIR"
  check_system
  check_bin_link
  lock

  local version id sha="" clean=0 name dir current previous candidate n
  version="$(sed -n 's/^version *= *"\([0-9A-Za-z.+_-]*\)".*/\1/p' "$PROJECT_DIR/pyproject.toml" | head -n 1)"
  [ -n "$version" ] || die "в pyproject.toml нет версии"
  if command -v git >/dev/null 2>&1 &&
    [ "$(git -C "$PROJECT_DIR" rev-parse --show-toplevel 2>/dev/null)" = "$PROJECT_DIR" ]; then
    sha="$(git -C "$PROJECT_DIR" rev-parse --short HEAD 2>/dev/null || true)"
    if [ -n "$sha" ] && [ -z "$(git -C "$PROJECT_DIR" status --porcelain 2>/dev/null)" ]; then
      clean=1
    fi
  fi
  if [ "$clean" -eq 1 ]; then
    id="$version-$sha"
  else
    # Без git или с правками код мог измениться: всегда собираем заново.
    id="$version-${sha:+$sha-}$(date +%Y%m%d-%H%M%S)"
  fi

  current="$(linked_name current)"
  previous="$(linked_name previous)"
  dir=""
  if [ "$clean" -eq 1 ]; then
    for candidate in "$current" "$previous"; do
      [ -n "$candidate" ] || continue
      if [ -f "$VERSIONS/$candidate/$COMPLETE" ] && [ "$(cat "$VERSIONS/$candidate/.source")" = "$id" ] &&
        verify "$VERSIONS/$candidate"; then
        name="$candidate"
        dir="$VERSIONS/$name"
        say "Версия $name уже собрана и исправна."
        if [ "$HAVE_CXX" -eq 1 ] && ! has_renderer "$dir"; then
          say "Собираю анимацию Франки..."
          build_renderer "$dir"
        fi
        break
      fi
    done
  fi

  if [ -z "$dir" ]; then
    name="$id"
    n=1
    # Действующую, предыдущую и запущенную версии не перезаписываем.
    while [ -e "$VERSIONS/$name" ] &&
      { [ "$name" = "$current" ] || [ "$name" = "$previous" ] || [ -n "$(pids_using "$VERSIONS/$name")" ]; }; do
      n=$((n + 1))
      name="$id.$n"
    done
    dir="$VERSIONS/$name"
    if [ -e "$dir" ]; then
      remove_version "$dir" # остаток прерванной установки
      [ ! -e "$dir" ] || die "мешает посторонний каталог $dir"
    fi

    PENDING="$dir"
    mkdir -- "$dir"
    : >"$dir/$MARKER"
    say "Собираю версию $name, это займёт несколько минут..."
    python3 -I -m venv "$dir/venv"
    # Копия исходников: сборка не пишет в ваш каталог и не берёт из него старый build/.
    mkdir "$dir/source"
    tar -C "$PROJECT_DIR" --exclude=__pycache__ --exclude='*.egg-info' --exclude=franky-render \
      -cf - pyproject.toml README.md LICENSE MANIFEST.in src | tar -C "$dir/source" -xf -
    "$dir/venv/bin/python" -I -m pip install --disable-pip-version-check "$dir/source[desktop,local]"
    rm -r -- "${dir:?}/source"
    if [ "$HAVE_CXX" -eq 1 ]; then
      say "Собираю анимацию Франки..."
      build_renderer "$dir"
    fi
    say "Проверяю новую версию..."
    verify "$dir" || die "новая версия не прошла проверку"
    printf '%s\n' "$id" >"$dir/.source"
    : >"$dir/$COMPLETE"
  fi

  if [ "$name" != "$current" ]; then
    [ -z "$current" ] || switch_link "versions/$current" "$APP_ROOT/previous"
    switch_link "versions/$name" "$APP_ROOT/current"
  fi
  PENDING=""
  mkdir -p "$BIN_DIR"
  switch_link "$LAUNCH_TARGET" "$BIN_LINK"
  install_shortcut
  prune

  say "Установлена версия $name."
  if [ -n "$(pids_using "$VERSIONS")" ]; then
    say "NeuroWave сейчас запущен: закройте его и откройте заново, чтобы перейти на эту версию."
  fi
  case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) say "$BIN_DIR пока не в PATH: выйдите из системы и войдите снова или запускайте $BIN_LINK" ;;
  esac
}

cmd_rollback() {
  [ -d "$APP_ROOT" ] || die "NeuroWave не установлен этим скриптом"
  check_bin_link
  lock
  local current previous
  current="$(linked_name current)"
  previous="$(linked_name previous)"
  [ -n "$previous" ] && [ "$previous" != "$current" ] && [ -f "$VERSIONS/$previous/$COMPLETE" ] ||
    die "предыдущей версии нет, откатываться не на что"
  "$VERSIONS/$previous/venv/bin/neurowave" --version >/dev/null ||
    die "предыдущая версия $previous не запускается, оставляю $current"
  switch_link "versions/$previous" "$APP_ROOT/current"
  [ -z "$current" ] || switch_link "versions/$current" "$APP_ROOT/previous"
  say "Активна версия $previous. Повторный rollback вернёт $current."
  if [ -n "$(pids_using "$VERSIONS")" ]; then
    say "NeuroWave сейчас запущен: перезапустите его."
  fi
}

cmd_status() {
  local dir name current previous mark
  current="$(linked_name current)"
  previous="$(linked_name previous)"
  if [ -z "$current" ]; then
    say "NeuroWave не установлен этим скриптом."
    return 0
  fi
  say "Каталог программы: $APP_ROOT"
  say "Команда: $BIN_LINK"
  for dir in "$VERSIONS"/*; do
    [ -d "$dir" ] || continue
    name="${dir##*/}"
    mark=""
    [ "$name" != "$previous" ] || mark=" (предыдущая)"
    [ "$name" != "$current" ] || mark=" (активная)"
    [ -f "$dir/$COMPLETE" ] || mark="$mark (не достроена)"
    [ -z "$(pids_using "$dir")" ] || mark="$mark (запущена)"
    say "  $name$mark"
  done
}

# Ярлык удаляется, только если он запускает нашу установку.
remove_shortcut() {
  if [ -f "$1" ] && grep -qF -- "Exec=\"$BIN_LINK\" " "$1"; then
    rm -f -- "$1"
  fi
}

cmd_uninstall() {
  local dir desktop=""
  if [ -d "$APP_ROOT" ]; then
    lock
    if [ -n "$(pids_using "$VERSIONS")" ]; then
      warn "NeuroWave сейчас запущен, я его не останавливаю: закройте окно сами"
    fi
    if command -v xdg-user-dir >/dev/null 2>&1; then
      desktop="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
    fi
    remove_shortcut "$DATA_HOME/applications/neurowave.desktop"
    remove_shortcut "${desktop:-$HOME/Desktop}/neurowave.desktop"
    if [ -L "$BIN_LINK" ] && [ "$(readlink "$BIN_LINK")" = "$LAUNCH_TARGET" ]; then
      rm -f -- "$BIN_LINK"
    fi
    for dir in "$VERSIONS"/*; do
      [ -d "$dir" ] || continue
      remove_version "$dir"
    done
    rm -f -- "$APP_ROOT/current" "$APP_ROOT/previous" "$APP_ROOT/neurowave.svg" "$APP_ROOT/.lock"
    rmdir -- "$VERSIONS" "$APP_ROOT" 2>/dev/null || warn "в $APP_ROOT остались посторонние файлы"
    say "Программа и ярлыки удалены."
  else
    say "NeuroWave не установлен этим скриптом."
  fi

  say "Ваши данные не тронуты:"
  if [ -n "${NEUROWAVE_HOME:-}" ]; then
    say "  $NEUROWAVE_HOME"
  else
    say "  настройки: ${XDG_CONFIG_HOME:-$HOME/.config}/neurowave"
    say "  история и файл токена: $DATA_HOME/neurowave"
    say "  кеш: ${XDG_CACHE_HOME:-$HOME/.cache}/neurowave"
    say "  журнал: ${XDG_STATE_HOME:-$HOME/.local/state}/neurowave"
  fi
  say "  токен также может лежать в системном хранилище паролей"
}

usage() {
  say "Использование: packaging/install.sh [install|rollback|status|uninstall]"
}

[ $# -le 1 ] || {
  usage >&2
  exit 2
}
[[ "$DATA_HOME" == /* && "$HOME" == /* ]] || die "HOME и XDG_DATA_HOME должны быть абсолютными путями"
[ -z "${SUDO_USER:-}" ] || die "запускайте без sudo: NeuroWave ставится в домашний каталог"

case "${1:-install}" in
  install) cmd_install ;;
  rollback) cmd_rollback ;;
  status) cmd_status ;;
  uninstall) cmd_uninstall ;;
  -h | --help) usage ;;
  *)
    usage >&2
    exit 2
    ;;
esac
