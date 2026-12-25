"""Starts our AI gateway, Sentinel, next to the web app.

Free web hosting starts one program. In a codespace we start Sentinel ourselves, in its own terminal;
online, nobody is there to do that. So the web app starts it as a second program on the same computer.

It uses one exact version of Sentinel. A later change there can't break or change this app.
"""

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

REPO = "https://github.com/suyogkadam1996/sentinel-llm-gateway"
VERSION = "e68dae7f4f74606998db4e664ef50d9630300ed1"
FOLDER = Path.home() / ".cache" / "opspilot" / "sentinel"
PORT = 8000
APP_NAME, BUDGET = "opspilot-web", "0.50"  # dollars per day, for all visitors together


def direct_address(url: str) -> str:
    """Neon offers two addresses. The "-pooler" one shares connections between programs, and our
    lock ("this request is mine") belongs to one connection. So we always use the direct one."""
    parts = urlsplit(url)
    if parts.hostname and parts.hostname.endswith(".neon.tech"):
        person, at, server = parts.netloc.rpartition("@")  # never touch the password
        parts = parts._replace(netloc=f"{person}{at}{server.replace('-pooler.', '.', 1)}")
    return urlunsplit(parts)


def other_database(url: str, name: str) -> str:
    """The same server, but another database on it."""
    return urlunsplit(urlsplit(url)._replace(path=f"/{name}"))


class Gateway:
    """Keeps Sentinel running. If it stops, ensure() starts it again."""

    def __init__(self, database_url: str):
        self.database_url = other_database(database_url, "sentinel")
        self.process, self.key = None, None
        self._download()
        self._prepare_database(database_url)
        self._start()

    def ensure(self):
        if self.process.poll() is not None:  # it has ended
            self._start()

    def close(self):
        self.process.terminate()
        self.process.wait(10)

    def _download(self):
        repo, version = os.environ.get("SENTINEL_REPO", REPO), os.environ.get("SENTINEL_VERSION", VERSION)
        if not (FOLDER / ".git").is_dir():
            FOLDER.parent.mkdir(parents=True, exist_ok=True)
            self._run("git", "clone", "--quiet", repo, str(FOLDER), folder=FOLDER.parent)
        self._run("git", "fetch", "--quiet", "origin")
        self._run("git", "checkout", "--quiet", "--force", version)

    def _prepare_database(self, main_url: str):
        with psycopg.connect(main_url, autocommit=True) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = 'sentinel'").fetchone():
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier("sentinel")))
        self._run(sys.executable, "scripts/setup_database.py")
        # A new key at every start. It lives only in the memory of this program.
        answer = self._run(sys.executable, "scripts/apps.py", "newkey", APP_NAME)
        if "SENTINEL_API_KEY=" not in answer:
            answer = self._run(sys.executable, "scripts/apps.py", "create", APP_NAME, "--budget", BUDGET)
        self.key = answer.split("SENTINEL_API_KEY=")[1].split()[0]

    def _start(self):
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "sentinel.main:create_app", "--factory",
             "--host", "127.0.0.1", "--port", str(PORT)],  # 127.0.0.1: not reachable from outside
            cwd=FOLDER, env=self._settings())
        for _ in range(60):
            if self.process.poll() is not None:
                raise RuntimeError("Sentinel could not start.")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2).close()
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Sentinel does not answer.")
        os.environ["SENTINEL_URL"] = f"http://127.0.0.1:{PORT}/v1"
        os.environ["SENTINEL_API_KEY"] = self.key

    def _settings(self) -> dict:
        return {**os.environ, "DATABASE_URL": self.database_url, "PYTHONPATH": str(FOLDER)}

    def _run(self, *command: str, folder: Path = FOLDER) -> str:
        done = subprocess.run(command, cwd=folder, env=self._settings(), capture_output=True, text=True,
                              timeout=120)
        if done.returncode != 0:
            # Without the output: it could contain the database address.
            raise RuntimeError(f"Preparing Sentinel failed at: {Path(command[0]).name} {command[1]}")
        return done.stdout
