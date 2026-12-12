"""No devices or external services are required."""

from __future__ import annotations

import math
import sys
import time

import pytest

from neurowave.franky.engine import AnalysisFrame, FrankyEngine, RULES, SILENT
from neurowave.franky.capture import LIVE, NO_AUDIO, Capture, pipewire_target, pulse_target


def active():
    e = FrankyEngine(0, automatic=True, seed=1)
    assert e.transport("track", 0, "local:a") == "smile"
    return e


def frame(e, at, beat=True, bass=0.94, energy=0.85):
    return AnalysisFrame(e.generation, at, bass, energy, beat, (0.6,) * 7)


def test_no_auto_without_consent():
    e = FrankyEngine(0)
    assert e.transport("track", 0, "local:a") is None
    assert e.event("liked", 1, e.generation, 1, "local:a") is None
    assert e.feed(frame(e, 1), 1)
    assert e.step(1.1).kick > 0.3
    e.transport("paused", 2)
    assert e.step(99).state == "paused"


def test_track_key_and_third_start():
    e = active()
    assert e.transport("track", 0.3, "local:a") is None
    gen = e.generation
    assert e.transport("track", 0.3, "local:a") is None and e.generation == gen
    assert e.transport("track", 0.6, "local:a") == "repeat"
    assert e.step(0.8).arch > 0.8
    assert not e.transport("track", 1.5, "other:a")
    assert not e.transport("track", 2, "local:a")


def test_skip_window_dedup_and_auto_next():
    e = active()
    for i in range(1, 9):
        e.transport("track", i, str(i))
        assert e.step(i + 0.1).emotion != "skips"
    for i in range(9, 14):
        e.transport("track", i, str(i))
        assert e.event("next", i, e.generation, i, str(i)) == ("skips" if i == 13 else None)
        assert not e.event("next", i + 0.01, e.generation, i, str(i))
    assert e.step(13.2).glance < -0.8
    for i in range(20, 141, 20):
        e.transport("track", i, str(i))
        assert not e.event("next", i, e.generation, i, str(i))


def test_manual_speech_and_preemption():
    e = active()
    assert not e.event("discovery", 0.2, e.generation, 0.2)
    assert e.event("joke", 4, e.generation, 4) == "joke"
    assert e.event("liked", 4.1, e.generation, 4.1, e.track) == "wink-left"
    assert not e.event("liked", 4.5, e.generation, 4.5, e.track)
    e.express("discovery", 19.3)
    assert not e.event("liked", 19.5, e.generation, 19.5, e.track)
    assert e.step(19.5).emotion == "discovery"
    e.speak(2, 20)
    e.voice_level(0.9, 20.16, 20.17)
    assert e.step(20.18).jaw > 12
    assert e.step(20.7).jaw == 0
    assert not e.event("liked", 21, e.generation, 21, e.track)
    assert e.step(22.01).emotion == "neutral"
    assert e.event("liked", 22.1, e.generation, 22.1, e.track) == "wink-right"
    assert e.transport("error", 22.2) is None and e.playing
    assert e.transport("failed", 22.3) == "failed" and not e.playing
    assert e.step(22.6).smile < 0
    assert not e.transport("failed", 23)


def test_stale_duplicate_and_invalid_inputs():
    e = active()
    assert not e.event("liked", 5, e.generation, 2, e.track)
    assert not e.event("liked", 5, e.generation, 5.25, e.track)
    assert not e.event("liked", 5, e.generation, 5, "soundcloud:a")
    assert not e.event("liked", 5, e.generation - 1, 5, e.track)
    assert e.feed(frame(e, 5), 5)
    assert not e.feed(frame(e, 5), 5.03)
    assert not e.feed(frame(e, 5.05), 5.02)
    assert not e.feed(frame(e, 5.1), 5.4)
    assert not e.feed(AnalysisFrame(e.generation, 6, 1, 0.7, True, (0.0,) * 6), 6)
    for value in (float("nan"), float("inf"), -1, 1.1):
        assert not e.feed(frame(e, 6, bass=value), 6)
    assert not e.event("unknown", 6, e.generation, 6)
    with pytest.raises(ValueError):
        e.speak(float("nan"), 7)


@pytest.mark.parametrize("event", ["track", "seek", "output", "paused", "stopped", "finished", "failed"])
def test_context_barrier(event):
    e = active()
    old = e.generation
    assert e.feed(frame(e, 4), 4)
    e.transport(event, 4.2, "local:b" if event == "track" else None)
    assert e.generation > old
    assert not e.feed(AnalysisFrame(old, 4.24, 1, 1, True), 4.25)
    assert not e.feed(frame(e, 4.19), 4.25)
    if event in ("paused", "stopped", "finished", "failed"):
        assert not e.feed(frame(e, 4.24), 4.25)
        e.transport("resumed", 4.3, "local:a")
    assert e.feed(frame(e, 4.45), 4.45)
    assert e.step(4.5).emotion != "bass"


def test_signal_lost_silence_and_calm():
    e = active()
    assert e.feed(frame(e, 3.2), 3.2)
    assert e.step(3.29).kick > 0.65
    assert e.feed(frame(e, 3.7), 3.7)
    p = e.step(3.81)
    assert p.emotion == "bass" and p.charge > 0.4 and min(p.bands) > 0.45
    q = e.step(4.5)
    assert q.state == "waiting" and q.kick == q.charge == 0 and max(q.bands) < 0.02
    for i in range(121):
        now = 5 + i * 0.02
        e.feed(frame(e, now, False, 0.13, 0.26), now)
        p = e.step(now)
    assert p.state == "chill" and p.left >= 0.5
    e.feed(AnalysisFrame(e.generation, 8, 0, 0, False), 8)
    assert e.step(8.1).state == "quiet"


def test_nod_eases_in_and_out_without_softening_the_light_pulse():
    e = active()
    assert e.feed(frame(e, 2, bass=1, energy=1), 2)
    poses = [e.step(2 + tick / 1000) for tick in range(361)]
    assert poses[0].nod == 0
    assert poses[10].nod < 0.04 and poses[10].kick > 0.3
    assert poses[95].nod == pytest.approx(1)
    assert 0 < poses[286].nod < 0.05 and poses[286].kick == 0
    assert poses[311].nod == 0
    assert all(a.nod <= b.nod for a, b in zip(poses[:95], poses[1:96], strict=True))
    assert all(a.nod >= b.nod for a, b in zip(poses[95:-1], poses[96:], strict=True))


@pytest.mark.parametrize("interval", [0.25, 0.30, 0.50])
@pytest.mark.parametrize("fps", [25, 30, 60])
def test_repeated_max_bass_keeps_neck_motion_bounded(interval, fps):
    e = FrankyEngine(0, seed=1)
    e.transport("track", 0, "local:a")
    previous = e.step(1.0)
    next_beat = 1.0
    for i in range(1, 3 * fps):
        now = 1.0 + i / fps
        if next_beat <= now:
            assert e.feed(frame(e, next_beat, bass=1, energy=1), now)
            next_beat += interval
        pose = e.step(now)
        assert abs(pose.pitch - previous.pitch) < 0.040  # at most 2.3 degrees per rendered frame
        assert abs(pose.roll - previous.roll) < 0.011
        assert abs(pose.drop - previous.drop) < 5.3
        assert pose.drop <= 11.0 + 1e-10
        previous = pose


def test_nod_releases_on_pause_and_stops_in_reduced_motion():
    e = active()
    assert e.feed(frame(e, 2), 2)
    peak = e.step(2.095).nod
    assert peak > 0.8
    e.transport("paused", 2.1)
    assert e.step(2.1).nod == peak
    assert 0 < e.step(2.2).nod < peak
    assert e.step(2.5).nod == 0
    e.transport("resumed", 3)
    assert e.feed(frame(e, 3), 3)
    assert e.step(3.095).nod > 0.8
    e.configure(3.1, reduced=True)
    pose = e.step(3.1)
    assert pose.nod == pose.pitch == pose.roll == pose.drop == 0


def test_rest_wake_mute_reduced_and_hidden():
    e = active()
    e.transport("paused", 1)
    assert e.step(92).state == "sleep"
    assert e.transport("resumed", 93) == "wake"
    assert e.step(93.24).brace > 0.8
    for option in ("muted", "reduced", "visible"):
        off = option != "visible"
        e.configure(94, **{option: off})
        assert not e.feed(frame(e, 94), 94)
        p = e.step(94)
        assert p.roll == p.charge == p.kick == 0 and p.bands == SILENT
        if option == "reduced":
            e.express("joke", 94)
            assert e.step(94.2).jaw > 0
        e.configure(94.3, **{option: not off})
    assert not e.event("liked", 94.5, e.generation, 94.2, e.track)


def test_pose_protocol_and_cooldown():
    e = active()
    assert len(RULES) == 9
    for idx, name in enumerate(
        ("wake", "wink-left", "wink-right", "speech", "bass", "repeat", "failed", "joke", "skips")
    ):
        t = idx * 2 + 1
        e.express(name, t)
        controls = e.step(t + 0.22).controls()
        assert len(controls) == 26 and all(math.isfinite(v) for v in controls)
        assert e.step(t + 1.02).emotion == "neutral"


def test_only_target_stream_and_no_default():
    props = {"application.process.id": "12"}
    stream = {"index": 0, "properties": props, "sink": 2}
    sinks = [{"index": 2, "monitor_source": "usb.monitor"}]
    assert pulse_target([stream], sinks, 13) is None
    assert pulse_target([stream, stream], sinks, 12) is None
    assert pulse_target([stream], [], 12) is None
    assert pulse_target([stream], [{"index": 2, "monitor_source": "mic"}], 12) is None
    cmd = pulse_target([stream], sinks, 12)
    assert cmd and "--monitor-stream=0" in cmd and "--device=usb.monitor" in cmd
    node = {
        "type": "PipeWire:Interface:Node",
        "info": {"props": dict(props, **{"object.serial": 123, "media.class": "Stream/Output/Audio"})},
    }
    cmd = pipewire_target([node], 12)
    assert cmd and cmd[cmd.index("--target") + 1] == "123" and "node.dont-fallback" in " ".join(cmd)
    assert not pipewire_target([node, node], 12)
    assert not pipewire_target([node], 77)
    node["info"]["props"]["media.class"] = "Audio/Source"
    assert not pipewire_target([node], 12)


@pytest.mark.parametrize(
    "freq,expected", [(0, None), (55, 0), (120, 1), (270, 2), (650, 3), (1400, 4), (3000, 5), (5100, 6)]
)
def test_real_stereo_spectrum(freq, expected):
    np = pytest.importorskip("numpy")
    from neurowave.franky.analyzer import Analyzer

    a = Analyzer(9)
    hits = []
    for i in range(98):
        sample = np.arange(i * 960, (i + 1) * 960)
        x = 18000 * np.sin(2 * np.pi * freq * sample / 48000)
        stereo = np.column_stack([x, -x]).astype("<i2").tobytes()
        f = a.push(stereo, i * 0.02)
        if f.beat:
            hits.append(i)
    if expected is None:
        assert f.energy == 0 and f.bands == SILENT
    else:
        assert f.bands[expected] > 0.75
        assert f.generation == 9
    assert len(hits) == (1 if freq in (55, 120) else 0)


def test_paced_pipe_restart_and_shutdown():
    pytest.importorskip("numpy")
    # Real child, real pipe, no speakers. Two writes per packet verify carry.
    script = "import sys,time; b=bytes(3840)\nfor i in range(200):\n for chunk in (b[:101],b[101:]):\n  sys.stdout.buffer.write(chunk); sys.stdout.flush(); time.sleep(.009)"
    c = Capture(lambda pid: [sys.executable, "-c", script])
    try:
        for gen in (1, 3):
            c.select(gen, 12)
            end = time.monotonic() + 3
            frames = ()
            while time.monotonic() < end and not frames:
                time.sleep(0.012)
                frames = c.drain()
            assert frames and all(f.generation == gen and f.bands == SILENT for f in frames)
        time.sleep(0.2)
        assert 0 < len(c.drain()) <= 10
        c.select(4, None)
        assert c.drain() == ()
    finally:
        c.close()
        c.join()
    assert not c._thread or not c._thread.is_alive()


def test_capture_discards_partial_packet_after_gap_and_marks_stale(monkeypatch):
    pytest.importorskip("numpy")
    from neurowave.franky.analyzer import Analyzer

    packets = []
    original_push = Analyzer.push

    def record(self, pcm, captured_at):
        packets.append(pcm)
        return original_push(self, pcm, captured_at)

    monkeypatch.setattr(Analyzer, "push", record)
    script = (
        "import sys,time\n"
        "w=sys.stdout.buffer\n"
        "w.write(bytes(3840) + bytes([127])*101); w.flush()\n"
        "time.sleep(.75)\n"
        "w.write(bytes([127])*3 + bytes(3840)); w.flush()\n"
        "time.sleep(.5)\n"
    )
    c = Capture(lambda pid: [sys.executable, "-c", script])
    try:
        c.select(1, 12)
        deadline = time.monotonic() + 3
        while (len(packets) < 1 or c.status != LIVE) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert packets and c.status == LIVE
        time.sleep(0.35)
        assert c.status == NO_AUDIO
        while (len(packets) < 2 or c.status != LIVE) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(packets) >= 2 and packets[1] == bytes(3840)
        assert c.status == LIVE
    finally:
        c.close()
        c.join()


def test_separated_bursts_and_phase_independent_timing():
    np = pytest.importorskip("numpy")
    from neurowave.franky.analyzer import Analyzer

    a = Analyzer(7)
    hits = []
    for i in range(250):
        t = np.arange(i * 960, (i + 1) * 960) / 48000
        x = 21000 * np.sin(2 * np.pi * 62 * t) * np.exp(-16 * (t % 0.5))
        f = a.push(np.column_stack([x, x]).astype("<i2").tobytes(), i / 50)
        if f.beat:
            hits.append(i / 50)
    assert len(hits) == 10
    assert max(abs(hit - i * 0.5) for i, hit in enumerate(hits)) <= 0.06


def test_repeated_missed_beat_does_not_stick():
    e = active()
    for i in range(10):
        now = 4 + 0.1 * i
        assert e.feed(frame(e, now, False), now)
        assert e.step(now).kick == 0
    e.feed(frame(e, 5), 5)
    e.feed(frame(e, 5.1), 5.1)
    assert e.step(5.16).emotion != "bass"
    assert e.step(8).kick == 0
    assert e.step(10).power == 0


def test_pause_releases_motion_without_accepting_stale_pcm():
    e = active()
    e.feed(frame(e, 4), 4)
    peak = e.step(4.08)
    e.transport("paused", 4.10)
    tail = e.step(4.22)
    assert not e.feed(frame(e, 4.25), 4.25)
    assert 0 < tail.drop < peak.drop
    p = e.step(4.51)
    assert p.power == p.pitch == p.drop == 0 and p.bands == SILENT


def test_packet_bursts_do_not_restart_the_beat_detector():
    pytest.importorskip("numpy")
    script = """import sys,time,struct,math
for i in range(12):
 data=b''.join(struct.pack('<hh',v,v) for v in (int(18000*math.sin(2*math.pi*50*j/48000)) for j in range(4800)))
 sys.stdout.buffer.write(data)
 sys.stdout.flush()
 time.sleep(.10)
"""
    c = Capture(lambda pid: [sys.executable, "-c", script])
    hits = []
    try:
        c.select(1, 100)
        end = time.monotonic() + 0.92
        while time.monotonic() < end:
            hits.extend(f for f in c.drain() if f.beat)
            time.sleep(0.01)
        assert len(hits) == 1
    finally:
        c.close()
        c.join()


def test_final_failure_visible_through_queue_finished():
    e = active()
    assert e.transport("failed", 1) == "failed"
    e.transport("finished", 1.01)
    assert e.step(1.2).emotion == "failed"
    assert e.step(2.4).emotion == "neutral"
    assert not e.playing and not e.accepts_audio


def test_speech_survives_transport_change_and_blocks_manual_clip():
    e = active()
    e.speak(2, 1)
    e.transport("track", 1.1, "local:b")
    e.express("joke", 1.2)
    assert e.step(1.4).emotion == "speech"
    e.transport("seek", 2.1)
    assert e.step(2.2).emotion == "speech"
    assert e.step(3.1).emotion == "neutral"


def test_native_pid_via_client_and_ambiguous_stream():
    client = {"type": "PipeWire:Interface:Client", "id": 10, "info": {"props": {"application.process.id": 42}}}
    props = {"media.class": "Stream/Output/Audio", "object.serial": 48, "client.id": "10"}
    node = {"type": "PipeWire:Interface:Node", "info": {"props": props}}
    assert pipewire_target([client, node], 42)
    assert not pipewire_target([client, node, node], 42)
    props["application.process.id"] = 45
    assert not pipewire_target([client, node], 42)
    assert pipewire_target([client, node], 45)
    stream = {"index": 0xFFFFFFFF, "sink": 1, "properties": {"application.process.id": 42}}
    assert not pulse_target([stream], [{"index": 1, "monitor_source": "usb.monitor"}], 42)
