"""./setup with a fake Docker, answering its questions through a real terminal."""

import os
import pty
import re
import select
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HASS, STT = "http://hass.example:8123", "tcp://stt.example:10300"
TOKEN = "good.token-1234"


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


PORT = free_port()  # the usual one may be taken by a real corrector in this computer
CONFIGURED = f"""# mine
STT_URI={STT}
HASS_URI={HASS}
LANGUAGES=es
#PORT=10310
PORT={PORT}
MAX_DELAY_MS=400
"""

# It knows one good address, one good token and one good speech-to-text.
FAKE_DOCKER = r"""#!/bin/sh
state=$FAKE_STATE
echo "$*" >>"$state/log"
value() { # value NAME: from the options if it is there, or from .env
	name=$1; shift
	for option in "$@"; do
		case $option in "$name="*) echo "${option#*=}"; return ;; esac
	done
	sed -n "s/^$name=//p" .env 2>/dev/null
}
check() {
	what=$1; shift
	hass=$(value HASS_URI "$@") stt=$(value STT_URI "$@")
	file=secrets/hass_token
	for option in "$@"; do
		case $option in *:/run/secrets/hass_token:ro) file=${option%%:/run/*} ;; esac
	done
	case $what in address | hass | all)
		if [ "$hass" != http://hass.example:8123 ]; then
			echo "Home Assistant cannot be reached at $hass: connection refused."; exit 10
		fi ;;
	esac
	case $what in hass | all)
		case $(cat "$file") in
		good.token-1234) ;;
		kid.token) echo "The token works, but its user is not an administrator."; exit 12 ;;
		*) echo "Home Assistant answers, but it rejects the token."; exit 11 ;;
		esac ;;
	esac
	case $what in stt | all)
		if [ "$stt" != tcp://stt.example:10300 ] || [ -f "$state/stt-is-off" ]; then
			echo "The speech-to-text cannot be reached at $stt: connection refused."; exit 20
		fi ;;
	esac
	echo "It answers ($what)."
}
case "$*" in
info) [ ! -f "$state/docker-is-off" ] ;;
"compose version --short") echo 2.30.0 ;;
"version -f"*) echo 29.0 ;;
"compose --progress plain build")
	[ ! -f "$state/build-fails" ] || { echo "no space left"; exit 1; } ;;
"compose up"*)
	port=$(value PORT); port=${port:-10310}
	if [ "$port" = "$(cat "$state/taken" 2>/dev/null)" ]; then
		echo "Bind for 0.0.0.0:$port failed: port is already allocated"; exit 1
	fi
	touch "$state/running" ;;
"compose ps"*) [ ! -f "$state/running" ] || echo id ;;
"compose port"*) [ ! -f "$state/running" ] || echo "0.0.0.0:$(value PORT)" ;;
"compose logs"*) echo "the log" ;;
"compose exec"*health)
	if [ -f "$state/dies" ]; then rm "$state/running"; exit 1; fi
	[ -f "$state/running" ] ;;
"compose exec"*check) check all ;;
"ps -q --filter publish="*) ;;
"run "*"check hass --language") check hass "$@" >/dev/null; echo es ;;
"run "*) for last in "$@"; do :; done; check "$last" "$@" ;;
*) echo "unexpected: $*" >&2; exit 64 ;;
esac
"""


# Makes the terminal the one of the process, so /dev/tty exists as it does for a person.
IN_A_TERMINAL = """
import fcntl, os, termios
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
os.execv("/bin/bash", ["bash", "setup"])
"""


class Folder:
    """A fresh copy of the project, with a Docker that does not exist."""

    def __init__(self, base: Path) -> None:
        self.path, self.state, tools = base / "project", base / "state", base / "bin"
        for folder in (self.path, self.state, tools):
            folder.mkdir()
        for name in ("setup", ".env.example", "compose.yaml"):
            shutil.copy(ROOT / name, self.path / name)
        (tools / "docker").write_text(FAKE_DOCKER)
        (tools / "docker").chmod(0o755)
        self.environment = {
            "PATH": f"{tools}:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(base),
            "FAKE_STATE": str(self.state),
            "LC_ALL": "en_US.UTF-8",
        }

    @property
    def env(self) -> str:
        return (self.path / ".env").read_text()

    @property
    def token(self) -> Path:
        return self.path / "secrets" / "hass_token"

    def configure(self, token: str = TOKEN) -> None:
        (self.path / ".env").write_text(CONFIGURED)
        self.token.parent.mkdir()
        self.token.write_text(token)

    def unattended(self) -> tuple[int, str]:
        result = subprocess.run(
            ["/bin/bash", "setup", "--yes"],
            cwd=self.path,
            env=self.environment,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
        return result.returncode, self._reviewed(result.stdout + result.stderr)

    def talk(self, *answers: tuple[str, str]) -> tuple[int, str]:
        """Answer each question when it appears."""
        terminal, inside = pty.openpty()
        child = subprocess.Popen(
            [sys.executable, "-c", IN_A_TERMINAL],
            cwd=self.path,
            env=self.environment,
            stdin=inside,
            stdout=inside,
            stderr=inside,
            start_new_session=True,
        )
        os.close(inside)
        output, seen = "", 0
        for question, answer in answers:
            while question not in output[seen:]:
                piece = self._read(terminal)
                assert piece, f"{question!r} was not asked:\n{output}"
                output += piece
            seen = output.index(question, seen) + len(question)
            time.sleep(0.05)  # `read -s` hides the text only once it starts waiting
            os.write(terminal, f"{answer}\n".encode())
        while piece := self._read(terminal):
            output += piece
        os.close(terminal)
        return child.wait(timeout=10), self._reviewed(output)

    @staticmethod
    def _read(terminal: int) -> str:
        if not select.select([terminal], [], [], 15)[0]:
            return ""
        try:
            return os.read(terminal, 65536).decode(errors="replace")
        except OSError:  # this is how Linux says that the other side has finished
            return ""

    def _reviewed(self, output: str) -> str:
        """Whatever happens, a token is never shown nor given to Docker as an option."""
        places = [output, (self.state / "log").read_text() if self._called else ""]
        places += [path.read_text() for path in self.path.glob(".env*")]
        for text in places:
            assert ".token" not in text, text
        assert "unexpectedly" not in output, output
        assert not (self.path / "secrets" / "hass_token.new").exists()
        return re.sub(r"\x1b\[\d*m", "", output)

    @property
    def _called(self) -> bool:
        return (self.state / "log").exists()


@pytest.fixture
def folder(tmp_path: Path) -> Folder:
    return Folder(tmp_path)


ENTER = ""
PREFERENCES: Sequence[tuple[str, str]] = (
    ("Languages", ENTER),
    ("Mode", ENTER),
    ("Send those names", ENTER),
    ("Phrases separated by commas", ENTER),
    ("custom_sentences folder", ENTER),
    ("Port for the corrector", ENTER),
)


def test_new_install(folder: Folder) -> None:
    code, output = folder.talk(
        ("Address of Home Assistant", "hass.example"),
        ("Paste the token", f"  Bearer {TOKEN} "),
        ("Address of your speech-to-text", "stt.example"),
        *PREFERENCES[:5],
        ("Port for the corrector", str(PORT)),
    )
    assert code == 0, output
    assert "Add integration → Wyoming Protocol" in output
    assert f"Port: {PORT}" in output
    assert folder.token.read_text() == f"{TOKEN}\n"
    assert folder.token.stat().st_mode & 0o777 == 0o600
    assert (folder.path / "data").is_dir()
    changed = set(folder.env.splitlines()) - set((ROOT / ".env.example").read_text().splitlines())
    assert changed == {f"STT_URI={STT}", f"HASS_URI={HASS}", "LANGUAGES=es", f"PORT={PORT}"}
    assert not (folder.path / ".env.bak").exists()


def test_only_what_fails_is_asked_again(folder: Folder) -> None:
    sentences = folder.path / "my sentences"
    sentences.mkdir()
    code, output = folder.talk(
        ("Address of Home Assistant", "http://localhost:8123"),
        ("Address of Home Assistant", "http://wrong.example:8123"),
        ("Address of Home Assistant", f"{HASS}/"),
        ("Paste the token", "bad.token"),
        ("Paste the token", "kid.token"),
        ("Paste the token", TOKEN),
        ("Address of your speech-to-text", "off.example:10300"),
        ("Address of your speech-to-text", "stt.example:10300"),
        ("Languages", "fr"),
        ("Languages", "es, en"),
        ("Mode", "observe"),
        ("Send those names", "maybe"),
        ("Send those names", "Yes"),
        ("Phrases separated by commas", 'say "hi"'),
        ("Phrases separated by commas", "dale comida a Ñoño,modo cine"),
        ("custom_sentences folder, or none", "/does/not/exist"),
        ("custom_sentences folder, or none", str(sentences)),
        ("Port for the corrector", "99999"),
        ("Port for the corrector", "10444"),
    )
    assert code == 0, output
    for explanation in (
        '"localhost" is the container itself',
        "wrong.example:8123: connection refused",
        "rejects the token",
        "not an administrator",
        "off.example:10300: connection refused",
        "Only es and en",
        "Type yes or no",
        "without quotes",
        "There is no folder /does/not/exist",
        "from 1 to 65535",
    ):
        assert explanation in output
    assert folder.token.read_text().strip() == TOKEN
    lines = folder.env.splitlines()
    assert "LANGUAGES=es,en" in lines
    assert "MODE=observe" in lines
    assert "SEND_NAMES_TO_STT=true" in lines
    assert "PHRASES=dale comida a Ñoño,modo cine" in lines
    assert "PORT=10444" in lines
    assert f"CUSTOM_SENTENCES={sentences}" in lines


def test_running_it_again_keeps_or_changes_the_settings(folder: Folder) -> None:
    folder.configure()
    code, output = folder.talk(("Keep the settings", ENTER))
    assert code == 0, output
    assert folder.env == CONFIGURED

    code, output = folder.talk(
        ("Keep the settings", "n"),
        ("Address of Home Assistant", ENTER),
        ("Address of your speech-to-text", ENTER),
        ("Languages", "en"),
        *PREFERENCES[1:],
    )
    assert code == 0, output
    assert folder.env == CONFIGURED.replace("LANGUAGES=es", "LANGUAGES=en")
    assert (folder.path / ".env.bak").read_text() == CONFIGURED


@pytest.mark.parametrize(
    ("before", "answer", "after"),
    [
        ("", ENTER, ""),
        ("", "n", ""),
        ("", "y", "SEND_NAMES_TO_STT=true\n"),
        ("SEND_NAMES_TO_STT=On\n", ENTER, "SEND_NAMES_TO_STT=On\n"),
        ("SEND_NAMES_TO_STT=true\n", "no", "SEND_NAMES_TO_STT=false\n"),
    ],
)
def test_the_names_are_only_sent_if_the_user_wants(
    folder: Folder, before: str, answer: str, after: str
) -> None:
    folder.configure()
    (folder.path / ".env").write_text(CONFIGURED + before)
    code, output = folder.talk(
        ("Keep the settings", "n"),
        ("Address of Home Assistant", ENTER),
        ("Address of your speech-to-text", ENTER),
        *PREFERENCES[:2],
        ("Send those names", answer),
        *PREFERENCES[3:],
    )
    assert code == 0, output
    assert "they will leave your home" in output
    assert folder.env == CONFIGURED + after


@pytest.mark.parametrize(
    ("before", "answer", "after"),
    [
        ('PHRASES="modo cine"\n', ENTER, 'PHRASES="modo cine"\n'),
        ("PHRASES=modo cine\n", "none", "PHRASES=\n"),
        ("PHRASES=modo cine\n", "a dormir", "PHRASES=a dormir\n"),
        ("", "a dormir", "PHRASES=a dormir\n"),
    ],
)
def test_the_phrases_can_be_kept_changed_or_removed(
    folder: Folder, before: str, answer: str, after: str
) -> None:
    folder.configure()
    (folder.path / ".env").write_text(CONFIGURED + before)
    code, output = folder.talk(
        ("Keep the settings", "n"),
        ("Address of Home Assistant", ENTER),
        ("Address of your speech-to-text", ENTER),
        *PREFERENCES[:3],
        ("Phrases separated by commas", answer),
        *PREFERENCES[4:],
    )
    assert code == 0, output
    assert folder.env == CONFIGURED + after


def test_update_without_questions(folder: Folder) -> None:
    folder.configure()
    (folder.path / "data").mkdir()
    (folder.path / "data" / "es.yaml").write_text("mine")
    code, output = folder.unattended()
    assert code == 0, output
    assert "up to date" in output
    assert folder.env == CONFIGURED
    assert (folder.path / "data" / "es.yaml").read_text() == "mine"
    assert "compose --progress plain build" in (folder.state / "log").read_text()


def test_without_questions_it_says_what_is_missing(folder: Folder) -> None:
    code, output = folder.unattended()
    assert code == 1
    assert "The address of Home Assistant is missing" in output

    (folder.path / ".env").write_text(f"HASS_URI={HASS}\n")
    code, output = folder.unattended()
    assert code == 1
    assert "token is missing" in output

    folder.token.write_text(TOKEN)
    code, output = folder.unattended()
    assert code == 1
    assert "address of your speech-to-text is missing" in output


def test_an_update_with_something_down_still_starts(folder: Folder) -> None:
    folder.configure(token="bad.token")
    code, output = folder.unattended()
    assert code == 1
    assert "rejects the token" in output
    assert "is running, but" in output
    assert (folder.state / "running").exists()

    code, output = folder.talk(
        ("Keep the settings", ENTER), ("Change that setting", ENTER), ("Paste the token", TOKEN)
    )
    assert code == 0, output

    (folder.state / "stt-is-off").touch()
    code, output = folder.unattended()
    assert code == 1
    assert "speech-to-text cannot be reached" in output


def test_a_busy_port(folder: Folder) -> None:
    folder.configure()
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        (folder.path / ".env").write_text(CONFIGURED.replace(str(PORT), str(port)))
        (folder.state / "taken").write_text(str(port + 1))  # only Docker will know about this one
        code, output = folder.talk(
            ("Keep the settings", "n"),
            ("Address of Home Assistant", ENTER),
            ("Address of your speech-to-text", ENTER),
            *PREFERENCES[:5],
            (f"Port {port} is already in use", ENTER),
            ("Docker could not use port", ENTER),
        )
    assert code == 0, output
    assert f"PORT={port + 2}" in folder.env.splitlines(), output


def test_when_docker_is_the_problem(folder: Folder) -> None:
    folder.configure()
    (folder.state / "dies").touch()
    code, output = folder.unattended()
    assert code == 1
    assert "the log" in output
    assert "The corrector stopped" in output
    (folder.state / "build-fails").touch()
    code, output = folder.unattended()
    assert code == 1
    assert "no space left" in output
    (folder.state / "docker-is-off").touch()
    code, output = folder.unattended()
    assert code == 1
    assert "Docker does not answer" in output
    folder.environment["PATH"] = "/usr/bin:/bin"
    if shutil.which("docker", path=folder.environment["PATH"]) is None:
        code, output = folder.unattended()
        assert code == 1
        assert "Docker is not installed" in output
