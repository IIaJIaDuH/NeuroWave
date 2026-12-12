#!/usr/bin/env bash
# Two mpv instances, private audio server, one virtual output, no physical device.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
  pulse|pipewire) export FRANKY_TEST_AO=$1 ;;
  *) echo "Usage: bash tools/check_franky_audio.sh pulse|pipewire" >&2; exit 2 ;;
esac
work=$(mktemp -d)
children=()
cleanup() {
    for child in "${children[@]}"; do kill "$child" 2>/dev/null || true; done
    for child in "${children[@]}"; do wait "$child" 2>/dev/null || true; done
    rm -rf -- "$work"
}
trap cleanup EXIT
export XDG_RUNTIME_DIR=$work XDG_STATE_HOME=$work/state XDG_CONFIG_HOME=$work/config
export PIPEWIRE_RUNTIME_DIR=$work PIPEWIRE_REMOTE=franky-pw PULSE_SERVER=unix:$work/franky-pulse
export PULSE_RUNTIME_PATH=$work/pulse PULSE_COOKIE=$work/cookie
wait_ready() {
    for _ in {1..80}; do
        if "$@" >/dev/null 2>&1; then return; fi
        sleep .05
    done
    echo "Audio server failed to start" >&2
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
    mkdir -p "$XDG_CONFIG_HOME/pipewire/pipewire.conf.d" "$XDG_CONFIG_HOME/wireplumber/wireplumber.conf.d"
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
    cat > "$XDG_CONFIG_HOME/wireplumber/wireplumber.conf.d/99-franky.conf" <<'CONF'
wireplumber.profiles = { main = {
    monitor.alsa = disabled
    monitor.bluez = disabled
    monitor.v4l2 = disabled
    monitor.libcamera = disabled
} }
CONF
    pipewire &
    children+=("$!")
    wait_ready pw-dump
    dbus-run-session -- wireplumber &
    children+=("$!")
    wait_ready wpctl status
    sleep .5
fi
python3 -m pytest tests/test_franky_audio_live.py -s --basetemp="$work/tests"
