"""Continuous Windows microphone capture for the wake-word listener."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2
CHUNK_SECONDS = 0.25
BUFFER_COUNT = 4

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


winmm.waveInGetNumDevs.restype = wintypes.UINT
winmm.waveInOpen.argtypes = [
    ctypes.POINTER(wintypes.HANDLE),
    wintypes.UINT,
    ctypes.POINTER(WAVEFORMATEX),
    ctypes.c_size_t,
    ctypes.c_size_t,
    wintypes.DWORD,
]
winmm.waveInOpen.restype = wintypes.UINT
winmm.waveInPrepareHeader.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
winmm.waveInPrepareHeader.restype = wintypes.UINT
winmm.waveInAddBuffer.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
winmm.waveInAddBuffer.restype = wintypes.UINT
winmm.waveInStart.argtypes = [wintypes.HANDLE]
winmm.waveInStart.restype = wintypes.UINT
winmm.waveInReset.argtypes = [wintypes.HANDLE]
winmm.waveInReset.restype = wintypes.UINT
winmm.waveInUnprepareHeader.argtypes = [wintypes.HANDLE, ctypes.POINTER(WAVEHDR), wintypes.UINT]
winmm.waveInUnprepareHeader.restype = wintypes.UINT
winmm.waveInClose.argtypes = [wintypes.HANDLE]
winmm.waveInClose.restype = wintypes.UINT
winmm.waveInGetErrorTextW.argtypes = [wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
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


def microphone_count() -> int:
    return int(winmm.waveInGetNumDevs())


class MicrophoneStream:
    def __init__(self) -> None:
        if microphone_count() < 1:
            raise RuntimeError(
                "No microphone was found. Plug in or enable a mic, then run this test again."
            )
        self._handle = wintypes.HANDLE()
        self._chunk_bytes = int(SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH * CHUNK_SECONDS)
        self._buffers = [ctypes.create_string_buffer(self._chunk_bytes) for _ in range(BUFFER_COUNT)]
        self._headers = [WAVEHDR() for _ in range(BUFFER_COUNT)]
        self._started = False

    def __enter__(self) -> "MicrophoneStream":
        fmt = pcm_format()
        check_ok(
            winmm.waveInOpen(
                ctypes.byref(self._handle),
                WAVE_MAPPER,
                ctypes.byref(fmt),
                0,
                0,
                CALLBACK_NULL,
            ),
            "Opening the microphone",
        )
        for header, buffer in zip(self._headers, self._buffers):
            header.lpData = ctypes.cast(buffer, ctypes.c_void_p)
            header.dwBufferLength = self._chunk_bytes
            header.dwBytesRecorded = 0
            header.dwFlags = 0
            header.dwLoops = 0
            check_ok(
                winmm.waveInPrepareHeader(self._handle, ctypes.byref(header), ctypes.sizeof(WAVEHDR)),
                "Preparing a microphone buffer",
            )
            check_ok(
                winmm.waveInAddBuffer(self._handle, ctypes.byref(header), ctypes.sizeof(WAVEHDR)),
                "Queueing a microphone buffer",
            )
        check_ok(winmm.waveInStart(self._handle), "Starting the microphone")
        self._started = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._handle:
            winmm.waveInReset(self._handle)
            for header in self._headers:
                winmm.waveInUnprepareHeader(self._handle, ctypes.byref(header), ctypes.sizeof(WAVEHDR))
            winmm.waveInClose(self._handle)
        self._started = False

    def read(self) -> bytes | None:
        if not self._started:
            raise RuntimeError("The microphone stream is not open.")
        for header, buffer in zip(self._headers, self._buffers):
            if header.dwFlags & WHDR_DONE:
                recorded = int(header.dwBytesRecorded)
                chunk = buffer.raw[:recorded]
                header.dwBytesRecorded = 0
                header.dwFlags &= ~WHDR_DONE
                check_ok(
                    winmm.waveInAddBuffer(self._handle, ctypes.byref(header), ctypes.sizeof(WAVEHDR)),
                    "Requeueing a microphone buffer",
                )
                return chunk
        time.sleep(0.01)
        return None
