"""Sets the tool up on this Mac, or ends it.

    python3 -m haushalt.install            build, ask for access, start at login
    python3 -m haushalt.install --remove   stop it and take it out of the login; data stays

`--home`, `--no-load` and `--no-access` let a test point every path elsewhere and keep
launchd and Reminders out of it.
"""

import argparse
import os
import plistlib
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from haushalt.bridge import Bridge
from haushalt.bridge_eventkit import EventKitBridge
from haushalt.daemon import PORT, data_dir, icloud_dir
from haushalt.store import secret, write_atomically

LABEL = "local.haushalt"
REPOSITORY = Path(__file__).resolve().parent.parent

Runner = Callable[[list[str]], int]


class Failed(Exception):
    """The message is German and meant for the person installing."""


def run(command: list[str]) -> int:
    return subprocess.run(command, check=False).returncode


def paths(home: Path) -> dict[str, Path]:
    return {
        "data": data_dir(home),
        "plist": home / "Library" / "LaunchAgents" / f"{LABEL}.plist",
        "webloc": home / "Desktop" / "Haushalt.webloc",
        "log": data_dir(home) / "haushalt.log",
        "helper": data_dir(home) / "reminders-helper",
    }


def agent(home: Path, port: int, python: str) -> dict[str, object]:
    where = paths(home)
    return {
        "Label": LABEL,
        "ProgramArguments": [
            python,
            "-m",
            "haushalt.daemon",
            "--port",
            str(port),
            "--data",
            str(where["data"]),
            "--icloud",
            str(icloud_dir(home)),
        ],
        "WorkingDirectory": str(REPOSITORY),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(where["log"]),
        "StandardErrorPath": str(where["log"]),
    }


def build_helper(helper: Path, run: Runner) -> None:
    """Compiled with its Info.plist inside, without which macOS does not ask for access."""
    source = REPOSITORY / "helper"
    compile_command = ["swiftc", str(source / "reminders.swift"), "-o", str(helper)]
    for flag in ("-sectcreate", "__TEXT", "__info_plist", str(source / "Info.plist")):
        compile_command += ["-Xlinker", flag]
    if run(compile_command) != 0:
        raise Failed("Der Helfer ließ sich nicht übersetzen. Sind die Command Line Tools da?")
    if run(["codesign", "--force", "--sign", "-", str(helper)]) != 0:
        raise Failed("Der Helfer ließ sich nicht signieren.")


def port_is_free(port: int) -> bool:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def install(
    home: Path,
    port: int = PORT,
    *,
    load: bool = True,
    access: bool = True,
    python: str = sys.executable,
    run: Runner = run,
    bridge: Callable[[Path], Bridge] = EventKitBridge,
    say: Callable[[str], None] = print,
) -> None:
    where = paths(home)
    target = f"gui/{os.getuid()}"
    previous = where["plist"].read_bytes() if where["plist"].exists() else None
    # Until the old service is stopped, a failure leaves it as it was.
    untouched = " Der bisher installierte Dienst läuft unverändert weiter." if previous else ""
    where["data"].mkdir(parents=True, exist_ok=True, mode=0o700)

    say("Übersetze den Helfer für die Erinnerungen …")
    built = where["helper"].with_name(where["helper"].name + ".new")
    try:
        build_helper(built, run)
    except (Failed, OSError) as error:
        raise Failed(f"{error}{untouched}") from error
    if built.exists():
        built.replace(where["helper"])
    token = secret(where["data"] / "token")
    if access:
        say("Bitte den Zugriff auf Erinnerungen erlauben, wenn macOS fragt …")
        answer = bridge(where["helper"]).call({"op": "request_access"})
        if not answer.get("ok"):
            say(
                "Noch kein Zugriff auf Erinnerungen. Erlaube ihn in den Systemeinstellungen "
                "unter „Datenschutz & Sicherheit“ → „Erinnerungen“."
            )

    taken = f"Der Port {port} ist belegt. Wähle mit --port einen anderen."
    if load and port != _port_of(previous) and not port_is_free(port):
        raise Failed(taken + untouched)
    where["plist"].parent.mkdir(parents=True, exist_ok=True)
    if load:
        run(["launchctl", "bootout", f"{target}/{LABEL}"])  # fails where nothing runs yet
    try:
        if load:
            for _ in range(50):
                if port_is_free(port):
                    break
                time.sleep(0.1)
            else:
                raise Failed(taken)
        where["plist"].write_bytes(plistlib.dumps(agent(home, port, python)))
        if load and run(["launchctl", "bootstrap", target, str(where["plist"])]) != 0:
            raise Failed("Der neue Hintergrunddienst ließ sich nicht starten.")
    except (Failed, OSError) as error:
        if not load:
            raise
        raise Failed(f"{error} {_back(where['plist'], previous, target, run)}") from error
    link = {"URL": f"http://127.0.0.1:{port}/#{token}"}
    try:
        where["webloc"].parent.mkdir(parents=True, exist_ok=True)
        write_atomically(where["webloc"], plistlib.dumps(link))  # readable by its owner alone
    except OSError as error:
        raise Failed(
            "Der Dienst läuft, aber die Datei auf dem Schreibtisch ließ sich nicht anlegen. "
            f"Starte install.command noch einmal und erlaube den Zugriff. ({error})"
        ) from error
    say(f"Fertig. Doppelklick auf {where['webloc']} öffnet den Wandplan.")


def _port_of(plist: bytes | None) -> int | None:
    if plist is None:
        return None
    try:
        arguments = plistlib.loads(plist)["ProgramArguments"]
        return int(arguments[arguments.index("--port") + 1])
    except plistlib.InvalidFileException, KeyError, ValueError, IndexError:
        return None


def _back(plist: Path, previous: bytes | None, target: str, run: Runner) -> str:
    """Starts the service as it was installed before, and says how things stand."""
    stopped = (
        "Haushalt läuft jetzt nicht. Ist die Ursache behoben, starte ihn mit einem "
        "Doppelklick auf install.command (im Terminal: ./install.command)."
    )
    if previous is None:
        return stopped
    plist.write_bytes(previous)
    old = _port_of(previous)
    held = old is not None and not port_is_free(old)  # by another program: ours is stopped
    if run(["launchctl", "bootstrap", target, str(plist)]) != 0:
        return stopped
    if held:
        return (
            "Der bisher installierte Dienst ist wieder eingerichtet, läuft aber erst, sobald "
            "der Port frei ist."
        )
    return "Der bisher installierte Dienst läuft wieder."


def remove(
    home: Path, *, load: bool = True, run: Runner = run, say: Callable[[str], None] = print
) -> None:
    where = paths(home)
    if load:
        run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"])
    where["plist"].unlink(missing_ok=True)
    where["webloc"].unlink(missing_ok=True)
    say(f"Beendet. Deine Daten bleiben in {where['data']}.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Haushalt einrichten oder beenden")
    parser.add_argument("--remove", action="store_true")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--no-load", action="store_true")
    parser.add_argument("--no-access", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.remove:
            remove(args.home, load=not args.no_load)
        else:
            install(args.home, args.port, load=not args.no_load, access=not args.no_access)
    except (Failed, OSError) as error:
        raise SystemExit(f"Abgebrochen: {error}") from error


if __name__ == "__main__":
    main()
