import pytest

from set_cues.analysis import is_variable_bitrate_mp3

BITRATES = [None, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320]


def frame(kbps, marker=b""):
    """One MPEG-1 layer 3 frame at 44.1 kHz."""
    size = 144 * kbps * 1000 // 44100
    header = bytes([0xFF, 0xFB, BITRATES.index(kbps) << 4, 0x64])
    return (header + bytes(32) + marker).ljust(size, b"\0")


def tag(content):
    size = len(content)
    return b"ID3\x04\0\0" + bytes([size >> 21 & 127, size >> 14 & 127, size >> 7 & 127, size & 127]) + content


CONSTANT = frame(320) * 40
VARIABLE = frame(128) * 30 + frame(192) * 10


@pytest.mark.parametrize("data,variable", [
    (CONSTANT, False),
    (VARIABLE, True),  # no marker at all
    (frame(128, b"Info") + CONSTANT, False),  # the marker frame has its own bitrate, which doesn't count
    (frame(128, b"Info") + VARIABLE, True),
    (frame(128, b"Xing") + CONSTANT, True),  # rekordbox goes by this marker, whatever the frames say
    (frame(128, b"Xing") + bytes(50) + CONSTANT, True),  # a few stray bytes after the marked frame
    (CONSTANT + frame(128) + CONSTANT, True),  # rekordbox counts any change of bitrate
    (frame(128, b"Info") + CONSTANT + b"TAG" + bytes(125), False),
    (tag(bytes(500)) + CONSTANT, False),
    (tag(bytes(500)) + VARIABLE, True),
    (tag(bytes(500)) + tag(frame(64) + bytes(300)) + CONSTANT, False),  # a stray frame header in cover art
    (CONSTANT + bytes(700) + CONSTANT, False),  # damage in the middle
    (CONSTANT + bytes(700) + VARIABLE, True),
    (b"", False),
    (b"\xff" * 5000, False),
])
def test_bitrate_type(tmp_path, data, variable):
    path = tmp_path / "a.mp3"
    path.write_bytes(data)
    assert is_variable_bitrate_mp3(path) is variable
