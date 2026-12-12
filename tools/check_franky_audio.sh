#!/usr/bin/env bash
# Two mpv instances, private audio server, one virtual output, no physical device.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  pulse|pipewire|pipewire-pulse) export FRANKY_TEST_AUDIO=$1 ;;
  *) echo "Usage: bash tools/check_franky_audio.sh pulse|pipewire|pipewire-pulse" >&2; exit 2 ;;
esac
work=$(mktemp -d)
children=()
cleanup() {
    local i
    for ((i=${#children[@]}-1; i>=0; i--)); do
        kill "${children[i]}" 2>/dev/null || true
        wait "${children[i]}" 2>/dev/null || true
    done
    rm -rf -- "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export XDG_RUNTIME_DIR=$work XDG_STATE_HOME=$work/state XDG_CONFIG_HOME=$work/config
export PIPEWIRE_RUNTIME_DIR=$work PIPEWIRE_REMOTE=franky-pw PULSE_SERVER=unix:$work/franky-pulse
export PULSE_RUNTIME_PATH=$work/pulse PULSE_COOKIE=$work/cookie
wait_ready() {
    for _ in {1..80}; do
        if "$@" >/dev/null 2>&1; then return; fi
        sleep .05
    done
    echo "Audio setup failed while checking $*" >&2
    exit 1
}
if [[ "$1" == pulse ]]; then
    pulseaudio -n --daemonize=no --exit-idle-time=-1 --use-pid-file=no \
        -L "module-native-protocol-unix socket=$work/franky-pulse" \
        -L "module-null-sink sink_name=frankytest rate=48000 channels=2" &
    children+=("$!")
    wait_ready pactl info
else
    # A private runtime and session bus, only the synthetic stereo sink.
    mkdir -p "$XDG_CONFIG_HOME/pipewire/pipewire.conf.d"
    cat > "$XDG_CONFIG_HOME/pipewire/pipewire.conf.d/99-franky.conf" <<'CONF'
context.properties = { core.name = franky-pw }
context.objects = [
    { factory = adapter args = {
        factory.name = support.null-audio-sink
        node.name = frankytest
        media.class = Audio/Sink
        audio.position = [ FL FR ]
    } }
]
CONF
    wp_config=$XDG_CONFIG_HOME/wireplumber
    if [[ $(wireplumber --version 2>&1) == *" 0.4."* ]]; then
        mkdir -p "$wp_config/main.lua.d" "$wp_config/bluetooth.lua.d"
        cat > "$wp_config/main.lua.d/99-franky.lua" <<'CONF'
alsa_monitor.enabled = false
v4l2_monitor.enabled = false
libcamera_monitor.enabled = false
CONF
        cat > "$wp_config/bluetooth.lua.d/99-franky.lua" <<'CONF'
bluez_monitor.enabled = false
bluez_midi_monitor.enabled = false
CONF
    else
        mkdir -p "$wp_config/wireplumber.conf.d"
        cat > "$wp_config/wireplumber.conf.d/99-franky.conf" <<'CONF'
wireplumber.profiles = { main = {
    monitor.alsa = disabled
    monitor.alsa-midi = disabled
    monitor.bluez = disabled
    monitor.bluez-midi = disabled
    monitor.v4l2 = disabled
    monitor.libcamera = disabled
} }
CONF
    fi
    export DBUS_SESSION_BUS_ADDRESS=unix:path=$work/dbus
    dbus-daemon --session --nofork --address="$DBUS_SESSION_BUS_ADDRESS" &
    children+=("$!")
    wait_ready test -S "$work/dbus"
    pipewire &
    children+=("$!")
    wait_ready pw-dump
    wireplumber &
    children+=("$!")
    wait_ready wpctl get-volume @DEFAULT_AUDIO_SINK@
    if [[ "$1" == pipewire-pulse ]]; then
        mkdir -p "$XDG_CONFIG_HOME/pipewire/pipewire-pulse.conf.d"
        cat > "$XDG_CONFIG_HOME/pipewire/pipewire-pulse.conf.d/99-franky.conf" <<CONF
pulse.properties = { server.address = [ "unix:$work/franky-pulse" ] }
CONF
        pipewire-pulse &
        children+=("$!")
        wait_ready pactl info
    fi
fi
python3 -m pytest tests/test_franky_audio_live.py -s --basetemp="$work/tests"
