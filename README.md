# MCU Serial Monitor (Python)

A local interactive serial monitor for embedded workflows on Windows, designed for cleaner command input than the default PlatformIO monitor.

## Features

- Real-time serial output
- Interactive command prompt with arrow-key history
- Persistent command history across sessions
- Configurable line endings (`LF`, `CRLF`, `CR`)
- Reconnect loop if device/port drops
- Slash commands for quick runtime control

## Requirements

- Windows
- Python 3.10+
- A serial device (for example Arduino Uno R4)

## Setup (PowerShell)

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Install As Command (PowerShell)

For global use across VS Code projects (no project venv activation), install to your user Python:

```powershell
C:/Python313/python.exe -m pip install --user .
```

If `mcu-serial` is not found, add your user scripts path and restart VS Code:

```powershell
setx PATH "$($env:PATH);$env:APPDATA\Python\Python313\Scripts"
```

For local development in this repo, editable install still works:

```powershell
python -m pip install -e .
```

Then run from any VS Code project terminal:

```powershell
mcu-serial --port COM5 --baud 115200 --ending LF
```

## Run

```powershell
python serial_monitor.py --port COM5 --baud 115200 --ending LF
```

or

```powershell
mcu-serial --port COM5 --baud 115200 --ending LF
```

If you omit `--port`, you can set it inside the monitor using `/port COM5`.

## Runtime Commands

- `/help`
- `/status`
- `/clear`
- `/connect`
- `/disconnect`
- `/port COMx`
- `/baud 115200`
- `/ending LF|CRLF|CR`
- `/quit`

## Notes

- Command history is saved to your user profile in `.mcu_serial_monitor_history`.
- Press Up/Down arrows to navigate previous commands (including prior sessions).
- If no CLI args are passed, defaults are loaded from `.vscode/tasks.json` (`--port`, `--baud`, `--ending`) when available.
- Press Ctrl+C while disconnected/retrying to cancel reconnect attempts; use `/connect` to resume.
- Ctrl+C keeps the app running at the prompt level; use `/quit` to exit cleanly.

## Optional VS Code task snippet

Add this to your `.vscode/tasks.json`:

```json
{
  "version": "2.0.0",
  "tasks": [
    {
      "label": "Run Serial Monitor",
      "type": "shell",
      "command": "mcu-serial",
      "args": [
        "--port",
        "COM5",
        "--baud",
        "115200",
        "--ending",
        "LF"
      ],
      "problemMatcher": []
    }
  ]
}
```
