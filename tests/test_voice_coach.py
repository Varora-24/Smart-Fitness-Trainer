"""Voice worker lifecycle checks; no actual speech subprocess is started."""
from threading import Event
from unittest.mock import patch

from core.utils.voice_coach import VoiceCoach


def test_voice_worker_stays_busy_until_subprocess_finishes():
    entered, release = Event(), Event()

    def speak(*args, **kwargs):
        assert kwargs["timeout"] == 20
        entered.set()
        assert release.wait(2)

    with patch("core.utils.voice_coach._ENGINE_AVAILABLE", True), \
         patch("subprocess.run", side_effect=speak):
        coach = VoiceCoach()
        coach.say("Hello")
        assert entered.wait(2)
        assert coach._busy
        release.set()


def test_browser_phrase_does_not_require_desktop_tts():
    with patch("core.utils.voice_coach._ENGINE_AVAILABLE", False):
        coach = VoiceCoach()
        coach.say("Keep good form", is_browser=True)
        assert coach.get_browser_phrase()[0] == "Keep good form"
