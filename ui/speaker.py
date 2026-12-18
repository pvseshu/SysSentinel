"""Speaks with the voice built into Windows or macOS. Offline, and nothing stays in memory between two announcements."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from monitor.host import MAC

# The words travel in an environment variable, so no program name can ever be read as a command.
# SAY_FILE writes a sound file instead of playing it. The tests use that.
_SCRIPT = ("$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Speech; "
           "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
           "if ($env:SAY_FILE) { $s.SetOutputToWaveFile($env:SAY_FILE) }; "
           "$s.Rate = 1; [Console]::Out.WriteLine('go'); $s.Speak($env:SAY_TEXT); $s.Dispose()")
_POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe")


class Speaker(QObject):
    talking = Signal(bool)              # while there is sound
    failed = Signal(str)
    LONGEST = 45_000                    # ms: a voice that hangs is ended

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process, self._next, self._stopped = None, None, False
        self._limit = QTimer(self, singleShot=True, interval=self.LONGEST, timeout=self.stop)

    @property
    def busy(self):
        return self._process is not None

    def say(self, text):
        """Speak now, or right after what is being said. Only the newest waiting announcement is kept."""
        if self.busy:
            self._next = text
            return
        p = self._process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("SAY_TEXT", text)
        p.setProcessEnvironment(env)
        (p.started if MAC else p.readyReadStandardOutput).connect(lambda: self.talking.emit(True))
        p.finished.connect(self._done)
        p.errorOccurred.connect(self._error)
        self._stopped = False
        if MAC:                                         # say reads the words from its input
            to_file = os.environ.get("SAY_FILE")
            p.start("/usr/bin/say", ["-o", to_file] if to_file else [])
            p.write(text.encode("utf-8"))
            p.closeWriteChannel()
        else:
            p.start(_POWERSHELL, ["-NoProfile", "-NonInteractive", "-Command", _SCRIPT])
        self._limit.start()

    def _error(self, why):
        if why == QProcess.ProcessError.FailedToStart:  # then "finished" never comes
            self._done(1)

    def _done(self, code=0, _=None):
        p, self._process = self._process, None
        self._limit.stop()
        self.talking.emit(False)
        if p:
            if code and not self._stopped:
                said = bytes(p.readAllStandardError().data()).decode("utf-8", "replace").strip()
                self.failed.emit(said.splitlines()[0][:200] if said else "the voice did not start")
            p.deleteLater()
        text, self._next = self._next, None
        if text:
            self.say(text)

    def stop(self):
        self._next = None
        if self._process:
            self._stopped = True
            self._process.kill()

    def close(self):
        """The app ends: be quiet at once."""
        p = self._process
        self.stop()
        if p:
            p.waitForFinished(2000)
