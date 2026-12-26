"""Step 1 microphone test: record one spoken sentence and play it back.

Uses only the Python standard library and Windows audio APIs, so this step
does not add third-party packages.
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import time
import wave
import winsound
from ctypes import wintypes
from pathlib import Path

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2
DEFAULT_SECONDS = 6
TARGET_PEAK = 26000
MAX_GAIN = 40.0
MIN_PEAK_TO_BOOST = 80
OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "mic_test.wav"

WAVE_FORMAT_PCM = 1
WAVE_MAPPER = 0xFFFFFFFF
CALLBACK_NULL = 0
WHDR_DONE = 0x00000001
MMSYSERR_NOERROR = 0

winmm = ctypes.WinDLL("winmm")


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class WAVEHDR(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


MAXPNAMELEN = 32


class WAVEINCAPSW(ctypes.Structure):
    _fields_ = [
        ("wMid", wintypes.WORD),
        ("wPid", wintypes.WORD),
        ("vDriverVersion", wintypes.UINT),
        ("szPname", wintypes.WCHAR * MAXPNAMELEN),
        ("dwFormats", wintypes.DWORD),
        ("wChannels", wintypes.WORD),
        ("wReserved1", wintypes.WORD),
    ]


winmm.waveInGetNumDevs.restype = wintypes.UINT
winmm.waveOutGetNumDevs.restype = wintypes.UINT
winmm.waveInGetDevCapsW.argtypes = [
    wintypes.UINT,
    ctypes.POINTER(WAVEINCAPSW),
    wintypes.UINT,
]
winmm.waveInGetDevCapsW.restype = wintypes.UINT

winmm.waveInOpen.argtypes = [
    ctypes.POINTER(wintypes.HANDLE),
    wintypes.UINT,
    ctypes.POINTER(WAVEFORMATEX),
    ctypes.c_size_t,
    ctypes.c_size_t,
    wintypes.DWORD,
]
winmm.waveInOpen.restype = wintypes.UINT

winmm.waveInPrepareHeader.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(WAVEHDR),
    wintypes.UINT,
]
winmm.waveInPrepareHeader.restype = wintypes.UINT

winmm.waveInAddBuffer.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(WAVEHDR),
    wintypes.UINT,
]
winmm.waveInAddBuffer.restype = wintypes.UINT

winmm.waveInStart.argtypes = [wintypes.HANDLE]
winmm.waveInStart.restype = wintypes.UINT

winmm.waveInStop.argtypes = [wintypes.HANDLE]
winmm.waveInStop.restype = wintypes.UINT

winmm.waveInReset.argtypes = [wintypes.HANDLE]
winmm.waveInReset.restype = wintypes.UINT

winmm.waveInUnprepareHeader.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(WAVEHDR),
    wintypes.UINT,
]
winmm.waveInUnprepareHeader.restype = wintypes.UINT

winmm.waveInClose.argtypes = [wintypes.HANDLE]
winmm.waveInClose.restype = wintypes.UINT

winmm.waveInGetErrorTextW.argtypes = [
    wintypes.UINT,
    wintypes.LPWSTR,
    wintypes.UINT,
]
winmm.waveInGetErrorTextW.restype = wintypes.UINT


def wave_error(code: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    winmm.waveInGetErrorTextW(code, buf, 256)
    text = buf.value.strip()
    return text or f"Windows audio error {code}"


def check_ok(code: int, action: str) -> None:
    if code != MMSYSERR_NOERROR:
        raise RuntimeError(f"{action} failed: {wave_error(code)}")


def pcm_format() -> WAVEFORMATEX:
    block_align = CHANNELS * SAMPLE_WIDTH
    fmt = WAVEFORMATEX()
    fmt.wFormatTag = WAVE_FORMAT_PCM
    fmt.nChannels = CHANNELS
    fmt.nSamplesPerSec = SAMPLE_RATE
    fmt.nAvgBytesPerSec = SAMPLE_RATE * block_align
    fmt.nBlockAlign = block_align
    fmt.wBitsPerSample = SAMPLE_WIDTH * 8
    fmt.cbSize = 0
    return fmt


def list_devices() -> tuple[int, int]:
    return int(winmm.waveInGetNumDevs()), int(winmm.waveOutGetNumDevs())


def microphone_names() -> list[str]:
    names: list[str] = []
    count = int(winmm.waveInGetNumDevs())
    for index in range(count):
        caps = WAVEINCAPSW()
        result = winmm.waveInGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(WAVEINCAPSW))
        if result == MMSYSERR_NOERROR:
            names.append(caps.szPname.strip() or f"Microphone {index}")
        else:
            names.append(f"Microphone {index}")
    return names


def record_seconds(seconds: float) -> bytes:
    inputs, outputs = list_devices()
    if inputs < 1:
        raise RuntimeError(
            "No microphone was found. Plug in or enable a mic, then run this test again."
        )
    if outputs < 1:
        raise RuntimeError(
            "No speaker or playback device was found. Enable sound output, then run this test again."
        )

    byte_count = int(SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH * seconds)
    buffer = ctypes.create_string_buffer(byte_count)
    header = WAVEHDR()
    header.lpData = ctypes.cast(buffer, ctypes.c_void_p)
    header.dwBufferLength = byte_count
    header.dwBytesRecorded = 0
    header.dwFlags = 0
    header.dwLoops = 0

    handle = wintypes.HANDLE()
    fmt = pcm_format()
    check_ok(
        winmm.waveInOpen(
            ctypes.byref(handle),
            WAVE_MAPPER,
            ctypes.byref(fmt),
            0,
            0,
            CALLBACK_NULL,
        ),
        "Opening the microphone",
    )

    prepared = False
    try:
        check_ok(
            winmm.waveInPrepareHeader(handle, ctypes.byref(header), ctypes.sizeof(WAVEHDR)),
            "Preparing the recording buffer",
        )
        prepared = True
        check_ok(
            winmm.waveInAddBuffer(handle, ctypes.byref(header), ctypes.sizeof(WAVEHDR)),
            "Queueing the recording buffer",
        )
        check_ok(winmm.waveInStart(handle), "Starting the recording")

        deadline = time.time() + seconds + 2
        while not (header.dwFlags & WHDR_DONE):
            if time.time() > deadline:
                winmm.waveInStop(handle)
                break
            time.sleep(0.05)

        winmm.waveInReset(handle)
        recorded = int(header.dwBytesRecorded)
        if recorded <= 0:
            raise RuntimeError("The microphone returned no audio. Check the input device and try again.")
        return buffer.raw[:recorded]
    finally:
        if prepared:
            winmm.waveInUnprepareHeader(handle, ctypes.byref(header), ctypes.sizeof(WAVEHDR))
        winmm.waveInClose(handle)


def save_wav(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(CHANNELS)
        wav_file.setsampwidth(SAMPLE_WIDTH)
        wav_file.setframerate(SAMPLE_RATE)
        wav_file.writeframes(pcm)


def play_wav(path: Path) -> None:
    winsound.PlaySound(str(path), winsound.SND_FILENAME)


def peak_amplitude(pcm: bytes) -> int:
    if not pcm:
        return 0
    usable = pcm[: len(pcm) - (len(pcm) % SAMPLE_WIDTH)]
    samples = memoryview(usable).cast("h")
    peak = 0
    for sample in samples:
        value = -sample if sample < 0 else sample
        if value > peak:
            peak = value
    return peak


def amplify_pcm(pcm: bytes) -> tuple[bytes, float, int, int]:
    """Raise a quiet recording toward a normal listening level."""
    original_peak = peak_amplitude(pcm)
    if original_peak < MIN_PEAK_TO_BOOST:
        return pcm, 1.0, original_peak, original_peak

    gain = TARGET_PEAK / original_peak
    if gain <= 1.05:
        return pcm, 1.0, original_peak, original_peak
    gain = min(gain, MAX_GAIN)

    usable = pcm[: len(pcm) - (len(pcm) % SAMPLE_WIDTH)]
    source = memoryview(usable).cast("h")
    boosted = bytearray(len(usable))
    dest = memoryview(boosted).cast("h")
    for index, sample in enumerate(source):
        value = int(sample * gain)
        if value > 32767:
            value = 32767
        elif value < -32768:
            value = -32768
        dest[index] = value
    boosted_bytes = bytes(boosted)
    return boosted_bytes, gain, original_peak, peak_amplitude(boosted_bytes)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Record a spoken sentence and play it back."
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=DEFAULT_SECONDS,
        help=f"How long to record, in seconds (default: {DEFAULT_SECONDS}).",
    )
    parser.add_argument(
        "--skip-prompt",
        action="store_true",
        help="Start recording immediately, without waiting for Enter.",
    )
    return parser.parse_args()


def main() -> int:
    if sys.platform != "win32":
        print("This microphone test is for Windows.")
        return 1

    args = parse_args()
    if args.seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1

    inputs, outputs = list_devices()
    print("Reaper Step 1: microphone test")
    print(f"Microphones found: {inputs}")
    for index, name in enumerate(microphone_names()):
        print(f"  [{index}] {name}")
    print(f"Playback devices found: {outputs}")
    print("Windows chooses the default microphone for this test.")
    print()

    if inputs < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1
    if outputs < 1:
        print("FAIL: No speaker or playback device was found. Enable sound output, then run this test again.")
        return 1

    print("When recording starts, say one clear sentence, for example:")
    print('  "Reaper, this is a microphone test."')
    print(f"Recording lasts {args.seconds:g} seconds, then the clip plays back.")
    print()

    if not args.skip_prompt:
        try:
            input("Press Enter when you are ready to speak...")
        except EOFError:
            print("No keyboard input was available, so recording will start now.")

    print("Recording... speak now.")
    try:
        pcm = record_seconds(args.seconds)
    except RuntimeError as error:
        print(f"FAIL: {error}")
        return 1

    boosted, gain, original_peak, boosted_peak = amplify_pcm(pcm)
    save_wav(OUTPUT_PATH, boosted)
    duration = len(boosted) / (SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH)
    print(f"Saved {duration:.1f} seconds of audio to {OUTPUT_PATH}")
    print(f"Original peak level: {original_peak} / 32767")
    if gain > 1.0:
        print(f"Raised quiet audio by {gain:.1f}x. Playback peak: {boosted_peak} / 32767")
    else:
        print(f"Playback peak level: {boosted_peak} / 32767")

    if original_peak < MIN_PEAK_TO_BOOST:
        print("FAIL: the recording is nearly silent. Check that the right microphone is selected and not muted.")
        return 1
    if original_peak < 500:
        print("The microphone level was very low. Playback was boosted, but Windows mic volume may still need raising.")

    print("Playing the recording back...")
    try:
        play_wav(OUTPUT_PATH)
    except RuntimeError as error:
        print(f"FAIL: playback failed: {error}")
        return 1

    print()
    print("PASS if you heard your own sentence clearly.")
    print("FAIL if the clip is silent, cut off, badly distorted, or from the wrong device.")
    print("Stop here and confirm the result before Step 2.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
