# Reaper

Windows voice assistant. Phase 1 is built one confirmed step at a time.

## Step 1: microphone test

Clone the repo, then from the project folder in PowerShell:

```powershell
git clone https://github.com/Pranav1044/Reaper.git
cd Reaper
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python mic_test.py
```

If you already cloned the repo, pull the latest microphone-test fix first, then run `python mic_test.py` again.

Speak one clear sentence when asked. The same sentence should play back through your speakers at a normal listening level.

A pass is a recording you can understand, with your words intact and loud enough to hear clearly. Then confirm before Step 2.
