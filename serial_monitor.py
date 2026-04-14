from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import serial
from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from prompt_toolkit.patch_stdout import patch_stdout


LINE_ENDINGS: dict[str, bytes] = {
    "LF": b"\n",
    "CRLF": b"\r\n",
    "CR": b"\r",
}


@dataclass
class SerialConfig:
    port: str | None
    baudrate: int
    line_ending: str = "LF"


class OutputRenderer:
    def __init__(self) -> None:
        self._print_lock = threading.Lock()

    def device(self, line: str) -> None:
        with self._print_lock:
            print(line)

    def info(self, message: str) -> None:
        with self._print_lock:
            print(f"[info] {message}")

    def error(self, message: str) -> None:
        with self._print_lock:
            print(f"[error] {message}", file=sys.stderr)


class SerialTransport:
    def __init__(self, config: SerialConfig) -> None:
        self._config = config
        self._serial: serial.Serial | None = None
        self._lock = threading.Lock()

    @property
    def config(self) -> SerialConfig:
        return self._config

    def open(self) -> None:
        with self._lock:
            if self._serial and self._serial.is_open:
                return
            if not self._config.port:
                raise ValueError("No serial port configured. Use /port COMx or --port.")

            self._serial = serial.Serial(
                port=self._config.port,
                baudrate=self._config.baudrate,
                timeout=0.2,
            )

    def close(self) -> None:
        with self._lock:
            if self._serial is not None:
                try:
                    self._serial.close()
                finally:
                    self._serial = None

    def is_open(self) -> bool:
        with self._lock:
            return self._serial is not None and self._serial.is_open

    def set_port(self, port: str) -> None:
        with self._lock:
            self._config.port = port

    def set_baudrate(self, baudrate: int) -> None:
        with self._lock:
            self._config.baudrate = baudrate

    def set_line_ending(self, line_ending: str) -> None:
        with self._lock:
            self._config.line_ending = line_ending

    def write_line(self, text: str) -> None:
        payload = text.encode("utf-8", errors="replace") + LINE_ENDINGS[self._config.line_ending]
        with self._lock:
            if not self._serial or not self._serial.is_open:
                raise serial.SerialException("Serial port is not connected.")
            self._serial.write(payload)
            self._serial.flush()

    def read_available(self) -> bytes:
        with self._lock:
            if not self._serial or not self._serial.is_open:
                raise serial.SerialException("Serial port is not connected.")
            waiting = self._serial.in_waiting
            size = waiting if waiting > 0 else 1
            return self._serial.read(size)


class SerialReader(threading.Thread):
    def __init__(
        self,
        transport: SerialTransport,
        renderer: OutputRenderer,
        stop_event: threading.Event,
        reconnect_delay: float = 2.0,
    ) -> None:
        super().__init__(daemon=True)
        self._transport = transport
        self._renderer = renderer
        self._stop_event = stop_event
        self._reconnect_delay = reconnect_delay
        self._buffer = ""
        self._was_connected = False
        self._auto_reconnect = True
        self._state_lock = threading.Lock()

    def enable_reconnect(self) -> None:
        with self._state_lock:
            self._auto_reconnect = True

    def disable_reconnect(self) -> None:
        with self._state_lock:
            self._auto_reconnect = False

    def reconnect_enabled(self) -> bool:
        with self._state_lock:
            return self._auto_reconnect

    def run(self) -> None:
        while not self._stop_event.is_set():
            if not self.reconnect_enabled():
                if self._transport.is_open():
                    self._transport.close()
                    self._was_connected = False
                time.sleep(0.1)
                continue

            if not self._transport.is_open():
                self._try_reconnect()
                continue

            try:
                chunk = self._transport.read_available()
                if not chunk:
                    continue
                self._process_chunk(chunk)
            except (serial.SerialException, OSError) as exc:
                if self._was_connected:
                    self._renderer.error(f"Connection lost: {exc}")
                self._transport.close()
                self._was_connected = False
                time.sleep(self._reconnect_delay)

    def _try_reconnect(self) -> None:
        port = self._transport.config.port
        if not port:
            time.sleep(0.2)
            return

        try:
            self._transport.open()
            self._renderer.info(
                f"Connected to {self._transport.config.port} @ {self._transport.config.baudrate}"
            )
            self._was_connected = True
            self._buffer = ""
        except (serial.SerialException, ValueError) as exc:
            self._renderer.error(f"Open failed on {port}: {exc}. Retrying...")
            time.sleep(self._reconnect_delay)

    def _process_chunk(self, chunk: bytes) -> None:
        text = chunk.decode("utf-8", errors="replace")
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self._renderer.device(line.rstrip("\r"))


class SerialMonitorApp:
    def __init__(self, config: SerialConfig) -> None:
        self._config = config
        self._renderer = OutputRenderer()
        self._transport = SerialTransport(config)
        self._stop_event = threading.Event()
        history_path = Path.home() / ".mcu_serial_monitor_history"
        self._session = PromptSession(history=FileHistory(str(history_path)))
        self._reader = SerialReader(self._transport, self._renderer, self._stop_event)

    def run(self) -> int:
        self._renderer.info("Type /help for commands.")
        self._reader.start()

        try:
            with patch_stdout():
                while not self._stop_event.is_set():
                    try:
                        line = self._session.prompt("serial> ")
                    except KeyboardInterrupt:
                        if not self._transport.is_open() and self._reader.reconnect_enabled():
                            self._reader.disable_reconnect()
                            self._renderer.info("Connection attempts canceled. Use /connect to retry.")
                        continue
                    except EOFError:
                        break

                    if not line.strip():
                        continue

                    if line.startswith("/"):
                        if self._handle_slash_command(line):
                            break
                        continue

                    try:
                        self._transport.write_line(line)
                    except (serial.SerialException, OSError) as exc:
                        self._renderer.error(str(exc))
        except KeyboardInterrupt:
            self._renderer.info("Interrupted. Exiting...")
        finally:
            self._stop_event.set()
            self._transport.close()

        return 0

    def _handle_slash_command(self, line: str) -> bool:
        parts = line.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd == "/help":
            self._renderer.info(
                "/help, /status, /clear, /connect, /disconnect, /port COMx, /baud 115200, /ending LF|CRLF|CR, /quit"
            )
            return False

        if cmd == "/status":
            connected = "connected" if self._transport.is_open() else "disconnected"
            reconnect = "on" if self._reader.reconnect_enabled() else "off"
            port = self._config.port or "(not set)"
            self._renderer.info(
                f"Status: {connected} | reconnect={reconnect} | port={port} | baud={self._config.baudrate} | ending={self._config.line_ending}"
            )
            return False

        if cmd == "/clear":
            os.system("cls" if os.name == "nt" else "clear")
            return False

        if cmd == "/port":
            if not arg:
                self._renderer.error("Usage: /port COMx")
                return False
            self._transport.close()
            self._transport.set_port(arg)
            if self._reader.reconnect_enabled():
                self._renderer.info(f"Port set to {arg}. Reconnecting...")
            else:
                self._renderer.info(f"Port set to {arg}. Reconnect is paused; use /connect.")
            return False

        if cmd == "/baud":
            if not arg.isdigit():
                self._renderer.error("Usage: /baud 115200")
                return False
            baud = int(arg)
            self._transport.close()
            self._transport.set_baudrate(baud)
            if self._reader.reconnect_enabled():
                self._renderer.info(f"Baud set to {baud}. Reconnecting...")
            else:
                self._renderer.info(f"Baud set to {baud}. Reconnect is paused; use /connect.")
            return False

        if cmd == "/ending":
            value = arg.upper()
            if value not in LINE_ENDINGS:
                self._renderer.error("Usage: /ending LF|CRLF|CR")
                return False
            self._transport.set_line_ending(value)
            self._renderer.info(f"Line ending set to {value}.")
            return False

        if cmd == "/disconnect":
            self._reader.disable_reconnect()
            self._transport.close()
            self._renderer.info("Disconnected. Use /connect to reconnect.")
            return False

        if cmd == "/connect":
            if not self._config.port:
                self._renderer.error("No port configured. Use /port COMx first.")
                return False
            self._reader.enable_reconnect()
            self._renderer.info("Reconnect enabled. Attempting connection...")
            return False

        if cmd == "/quit":
            self._renderer.info("Bye.")
            return True

        self._renderer.error("Unknown command. Use /help.")
        return False


def _read_defaults_from_tasks_json() -> dict[str, str]:
    tasks_path = Path(".vscode") / "tasks.json"
    if not tasks_path.exists():
        return {}

    try:
        data = json.loads(tasks_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    tasks = data.get("tasks")
    if not isinstance(tasks, list):
        return {}

    for task in tasks:
        if not isinstance(task, dict):
            continue
        args = task.get("args")
        if not isinstance(args, list):
            continue

        values = [item for item in args if isinstance(item, str)]
        parsed: dict[str, str] = {}
        for i, token in enumerate(values):
            if token == "--port" and i + 1 < len(values):
                parsed["port"] = values[i + 1]
            elif token == "--baud" and i + 1 < len(values):
                parsed["baud"] = values[i + 1]
            elif token == "--ending" and i + 1 < len(values):
                parsed["ending"] = values[i + 1]

        if parsed:
            return parsed

    return {}


def parse_args() -> SerialConfig:
    defaults = _read_defaults_from_tasks_json()
    ending_default = defaults.get("ending", "LF").upper()
    if ending_default not in LINE_ENDINGS:
        ending_default = "LF"

    baud_default = defaults.get("baud", "115200")
    try:
        parsed_baud_default = int(baud_default)
    except ValueError:
        parsed_baud_default = 115200

    parser = argparse.ArgumentParser(description="Interactive serial monitor for embedded development")
    parser.add_argument("--port", default=defaults.get("port"), help="Serial port (for example COM5)")
    parser.add_argument("--baud", type=int, default=parsed_baud_default, help="Baud rate")
    parser.add_argument(
        "--ending",
        choices=list(LINE_ENDINGS.keys()),
        default=ending_default,
        help="Line ending for sent commands",
    )
    args = parser.parse_args()
    return SerialConfig(port=args.port, baudrate=args.baud, line_ending=args.ending)


def main() -> int:
    config = parse_args()
    app = SerialMonitorApp(config)
    return app.run()


if __name__ == "__main__":
    raise SystemExit(main())
