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

Speak one clear sentence when asked. The same sentence should play back through your speakers.

A pass is a recording you can understand, with your words intact. Then confirm before Step 2.
