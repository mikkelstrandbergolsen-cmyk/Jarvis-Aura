#!/usr/bin/env python3
"""
J.A.R.V.I.S. – ett skript for å starte alt på Macen.

    python3 oppstart.py              # vanlig start
    python3 oppstart.py --lokal      # tving lokal server (uten Render)
    python3 oppstart.py --ingen-nettleser

Hva det gjør:
 1. Lager et eget Python-miljø (.venv) i denne mappen og installerer alt som trengs, første gang.
 2. Lager jarvis_config.json med en hemmelig nøkkel, første gang.
 3. Finner Jarvis-serveren på Render (lagret adresse, ellers kjente navn). Finnes den ikke,
    startes serveren lokalt på Macen i stedet – da virker alt med en gang.
 4. Åpner Jarvis i Safari og kobler Macen til, med automatisk ny tilkobling hvis nettet faller.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv"
VENV_PY = VENV / "bin" / "python"
CONFIG = HERE / "jarvis_config.json"
REQS = [HERE / "requirements-mac.txt", HERE / "server" / "requirements.txt"]
LOCAL_PORT = 8765
RENDER_GUESSES = [
    "https://jarvis-agent.onrender.com",
    "https://jarvis-cloud.onrender.com",
    "https://jarvis-aura.onrender.com",
]


def say(msg: str) -> None:
    print(f"\033[96m[JARVIS]\033[0m {msg}", flush=True)


# ---------------------------------------------------------------- 1. miljø + pakker
def ensure_environment() -> None:
    in_venv = Path(sys.prefix).resolve() == VENV.resolve()
    if not in_venv:
        if not VENV_PY.exists():
            say("Første oppstart: lager eget Python-miljø …")
            subprocess.run([sys.executable, "-m", "venv", str(VENV)], check=True)
        os.execv(str(VENV_PY), [str(VENV_PY), str(Path(__file__).resolve()), *sys.argv[1:]])

    digest = hashlib.sha256(b"".join(p.read_bytes() for p in REQS)).hexdigest()
    marker = VENV / ".installert"
    if marker.exists() and marker.read_text() == digest:
        return
    say("Installerer pakker (websockets, requests, server-pakker) … dette tar et minutt første gang.")
    pip = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-q"]
    subprocess.run([*pip, "--upgrade", "pip"], check=True)
    for req in REQS:
        subprocess.run([*pip, "-r", str(req)], check=True)
    marker.write_text(digest)
    say("Pakker installert.")


# ---------------------------------------------------------------- 2. konfig
def load_config() -> dict:
    defaults = {
        "server_url": "",
        "token": secrets.token_urlsafe(32),
        "whatsapp_nummer": "",
        "kalenderfiler": ["Diverse ting som skjer.ics"],
        "anthropic_api_key": "",
        "openai_api_key": "",
        "_info": ("server_url fylles inn automatisk. API-nøklene brukes bare når serveren kjører lokalt; "
                  "på Render legges de inn som miljøvariabler. whatsapp_nummer: ditt nummer med landkode, f.eks. +4791234567."),
    }
    cfg = json.loads(CONFIG.read_text(encoding="utf-8")) if CONFIG.exists() else {}
    changed = not CONFIG.exists()
    for k, v in defaults.items():
        if k not in cfg:
            cfg[k] = v
            changed = True
    if changed:
        save_config(cfg)
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    os.chmod(CONFIG, 0o600)


# ---------------------------------------------------------------- 3. finn serveren
def probe(url: str, timeout: float) -> dict | None:
    import requests
    try:
        r = requests.get(url.rstrip("/") + "/api/hello", timeout=timeout)
        data = r.json()
        return data if data.get("app") == "jarvis-agent" else None
    except Exception:
        return None


def find_render(cfg: dict) -> tuple[str, dict] | None:
    candidates = [cfg["server_url"]] if cfg.get("server_url") and "127.0.0.1" not in cfg["server_url"] else []
    candidates += [u for u in RENDER_GUESSES if u not in candidates]
    say("Leter etter Jarvis på Render (en sovende gratis-server kan bruke opptil ett minutt på å våkne) …")
    for timeout in (8, 60):
        for url in candidates:
            info = probe(url, timeout)
            if info:
                return url, info
        if not cfg.get("server_url"):
            break  # ingen lagret adresse: ikke vent et helt minutt på gjetninger
    return None


def ask_for_render_url(cfg: dict) -> tuple[str, dict] | None:
    if not sys.stdin.isatty():
        return None
    print()
    say("Fant ingen Jarvis på Render. Lim inn adressen fra Render-dashbordet (f.eks. https://navn.onrender.com),")
    say("eller trykk bare Enter for å kjøre alt lokalt på Macen.")
    url = input("    Render-adresse: ").strip().rstrip("/")
    if not url:
        return None
    if not url.startswith("http"):
        url = "https://" + url
    info = probe(url, 60)
    if not info:
        say(f"{url} svarer ikke som Jarvis (er den nye koden deployet?). Kjører lokalt i stedet.")
        return None
    return url, info


def free_port() -> int:
    import socket
    for port in range(LOCAL_PORT, LOCAL_PORT + 50):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit("Fant ingen ledig port for den lokale serveren.")


def start_local_server(cfg: dict) -> tuple[str, subprocess.Popen]:
    url = f"http://127.0.0.1:{free_port()}"
    env = dict(os.environ, JARVIS_TOKEN=cfg["token"])
    if cfg.get("anthropic_api_key"):
        env["ANTHROPIC_API_KEY"] = cfg["anthropic_api_key"]
    if cfg.get("openai_api_key"):
        env["OPENAI_API_KEY"] = cfg["openai_api_key"]
    log = open(HERE / "jarvis_server.log", "a", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--app-dir", str(HERE / "server"),
         "--host", "127.0.0.1", "--port", url.rsplit(":", 1)[1], "--log-level", "warning"],
        env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    for _ in range(60):
        if probe(url, 1):
            return url, proc
        if proc.poll() is not None:
            break
        time.sleep(0.5)
    proc.terminate()
    raise SystemExit("Den lokale serveren startet ikke. Se jarvis_server.log.")


def render_setup_help(cfg: dict) -> None:
    try:
        subprocess.run(["pbcopy"], input=cfg["token"].encode(), check=True)
        copied = " (den ligger allerede på utklippstavlen)"
    except Exception:
        copied = ""
    say("Render-serveren mangler nøkkelen. Gjør dette ÉN gang:")
    print(f"    Render → tjenesten din → Environment → legg til JARVIS_TOKEN = {cfg['token']}{copied}")
    print("    Lagre (Render starter på nytt av seg selv). Macen kobler seg til automatisk etterpå.\n")


# ---------------------------------------------------------------- 4. start
def open_browser(url: str, token: str) -> None:
    full = f"{url}/#token={token}"
    if Path("/Applications/Safari.app").exists():
        subprocess.run(["open", "-a", "Safari", full])  # Safari viser Premium-stemmer (Henrik) mest pålitelig
    else:
        subprocess.run(["open", full])


def main() -> None:
    if sys.platform != "darwin":
        raise SystemExit("oppstart.py er laget for macOS.")
    ensure_environment()
    import asyncio
    import mac_klient

    cfg = load_config()
    args = set(sys.argv[1:])
    server_proc = None

    found = None if "--lokal" in args else (find_render(cfg) or ask_for_render_url(cfg))
    if found:
        url, info = found
        if cfg.get("server_url") != url:
            cfg["server_url"] = url
            save_config(cfg)
        say(f"Fant Jarvis på {url}")
        if not info.get("configured"):
            render_setup_help(cfg)
    else:
        url, server_proc = start_local_server(cfg)
        say(f"Kjører Jarvis lokalt på {url}")
        if not cfg.get("anthropic_api_key"):
            say("Tips: legg inn anthropic_api_key i jarvis_config.json for full språkforståelse "
                "(uten den forstår Jarvis de vanligste kommandoene).")

    if "--ingen-nettleser" not in args:
        open_browser(url, cfg["token"])
    try:
        asyncio.run(mac_klient.run(url, cfg["token"], cfg))
    except KeyboardInterrupt:
        say("Avslutter. Ha det, sir.")
    finally:
        if server_proc:
            server_proc.terminate()


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    main()
