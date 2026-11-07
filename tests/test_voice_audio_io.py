import struct
import sys
import types

import numpy as np
import pytest

from thesis_agent.voice import audio_io


def test_pcm_round_trip():
    pcm = struct.pack("<4h", 0, 16384, -16384, 32767)
    samples = audio_io.pcm16_to_float32(pcm)
    assert samples.dtype == np.float32
    assert samples.max() <= 1.0 and samples.min() >= -1.0
    assert audio_io.float32_to_pcm16(samples) == pcm


def test_odd_length_pcm_raises():
    with pytest.raises(ValueError):
        audio_io.pcm16_to_float32(b"\x00\x01\x02")


def test_float32_to_pcm16_clips():
    pcm = audio_io.float32_to_pcm16(np.array([2.0, -2.0], dtype=np.float32))
    assert struct.unpack("<2h", pcm) == (32767, -32768)


class FakeStream:
    def __init__(self, sd, callback, samplerate, blocksize):
        self.sd, self.callback, self.blocksize = sd, callback, blocksize

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def feed(self):
        block = np.full((self.blocksize, 1), 100, dtype=np.int16)
        self.callback(block, self.blocksize, None, None)


def _fake_sd(monkeypatch, feeds):
    sd = types.SimpleNamespace()
    streams = []

    def InputStream(**kw):
        s = FakeStream(sd, kw["callback"], kw["samplerate"], kw.get("blocksize", 1600))
        streams.append(s)
        return s

    sd.InputStream = InputStream
    monkeypatch.setattr(audio_io, "_import_sounddevice", lambda: sd)
    return streams


def test_record_push_to_talk_uses_start_and_stop_callbacks(monkeypatch):
    streams = _fake_sd(monkeypatch, None)
    events = []

    def stop():
        events.append("stop")
        streams[0].feed()
        streams[0].feed()

    pcm = audio_io.record_push_to_talk(16000, start=lambda: events.append("start"), stop=stop)
    assert events == ["start", "stop"]
    assert len(pcm) == 2 * 1600 * 2  # two blocks, int16


def test_record_push_to_talk_respects_max_seconds(monkeypatch):
    import threading
    import time

    streams = _fake_sd(monkeypatch, None)

    def feeder():
        # the microphone keeps delivering audio for a while
        for _ in range(50):
            if streams:
                streams[0].feed()
            time.sleep(0.01)

    def never_pressed():
        threading.Thread(target=feeder, daemon=True).start()
        time.sleep(3)  # the user never presses Enter

    t0 = time.time()
    pcm = audio_io.record_push_to_talk(16000, start=lambda: None, stop=never_pressed, max_seconds=0.3)
    assert time.time() - t0 < 2
    assert 0 < len(pcm) <= int(0.3 * 16000) * 2
