"""Speech through VoiceOver, by way of Prism, with the rules macOS adds.

Prism 0.18.4 has two speech backends on macOS: "VoiceOver (macOS)", which speaks
through the user's own VoiceOver voice and settings, and AVSpeech, the system
voice, used when VoiceOver is off. Three things differ from Windows:

1. VoiceOver speech needs a window. Prism posts the text as an accessibility
   announcement on the app's window (or, when the user has allowed it, sends
   VoiceOver an Apple Event), and its VoiceOver backend refuses to start before
   a window exists. Open the pygame display first, then create Speech, or the
   game falls back to the system voice even with VoiceOver running.

2. Speech is delivered on the main thread's run loop, which pygame services
   whenever it pumps events. Speak from the main thread; text spoken while it is
   busy (a long load) is heard at the next pygame.event.get() or pump().

3. Prism chooses its backend once. VoiceOver is toggled with Command-F5 at any
   moment, so Speech listens to Prism's availability reports and chooses again
   when VoiceOver starts or stops.

The VoiceOver backend cannot stop speech or write braille on its own: VoiceOver
shows what it speaks on a braille display itself, and new speech replaces old.
"""

from __future__ import annotations

import logging
import threading

import prism
from prism.common import PrismBackendNotAvailableError

log = logging.getLogger(__name__)


class Speech:
    """Speaks through the best backend Prism has, following VoiceOver as it comes and goes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stale = True
        self._backend: prism.Backend | None = None
        # Availability reports arrive on a thread of Prism's binding; they only
        # mark the choice stale, and the next speak() on the main thread acts.
        self._context = prism.Context(
            on_availability=self._on_availability,
            on_baseline=self._mark_stale,
            poll_interval_ms=500,
        )

    def _on_availability(self, backend_id, name: str, available: bool) -> None:
        log.info("speech backend %s is now %s", name, "available" if available else "unavailable")
        self._mark_stale()

    def _mark_stale(self) -> None:
        with self._lock:
            self._stale = True

    def backend(self) -> prism.Backend | None:
        """The backend in use, chosen again if VoiceOver has started or stopped."""
        with self._lock:
            stale, self._stale = self._stale, False
        if stale or self._backend is None:
            try:
                backend = self._context.create_best()
            except ValueError:
                log.warning("no speech backend is available")
                backend = None
            if backend is not None and (self._backend is None or backend.name != self._backend.name):
                log.info("speaking through %s", backend.name)
            self._backend = backend
        return self._backend

    @property
    def name(self) -> str:
        backend = self.backend()
        return backend.name if backend is not None else "none"

    @property
    def is_voiceover(self) -> bool:
        return self.name.startswith("VoiceOver")

    def speak(self, text: str, interrupt: bool = True) -> bool:
        """Speaks text (and brailles it, where the backend can); False if nothing could."""
        if not text.strip():
            return False
        for _attempt in range(2):
            backend = self.backend()
            if backend is None:
                return False
            try:
                backend.output(text, interrupt=interrupt)
                return True
            except PrismBackendNotAvailableError:
                # VoiceOver quit between availability samples: choose again, once.
                log.info("%s is no longer available, choosing again", backend.name)
                self._mark_stale()
            except (prism.PrismError, ValueError, UnicodeError) as error:
                # Text Prism refuses (a NUL character, a lone surrogate) or a failed backend.
                log.warning("%s could not speak %r: %s", backend.name, text[:80], error)
                return False
        return False
