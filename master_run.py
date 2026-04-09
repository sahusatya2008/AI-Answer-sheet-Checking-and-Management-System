#!/usr/bin/env python3
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent
VENV_DIR = ROOT / ".venv"
VENV_PYTHON = VENV_DIR / "bin" / "python"
REQUIREMENTS_FILE = ROOT / "requirements.txt"
TMP_DIR = ROOT / ".tmp"
LOG_DIR = ROOT / "runtime" / "logs"

SERVICES = [
    ("ocr_engine", "app.services.ocr_engine.main:app", 8011),
    ("semantic_engine", "app.services.semantic_engine.main:app", 8012),
    ("evaluation_engine", "app.services.evaluation_engine.main:app", 8013),
    ("marking_scheme_engine", "app.services.marking_scheme_engine.main:app", 8014),
    ("feedback_engine", "app.services.feedback_engine.main:app", 8015),
    ("plagiarism_engine", "app.services.plagiarism_engine.main:app", 8016),
    ("audit_engine", "app.services.audit_engine.main:app", 8017),
    ("input_ingestion", "app.services.input_ingestion.main:app", 8010),
    ("gateway", "app.services.api_gateway.main:app", 8000),
]

MODULE_FIXES = {
    "fastapi": "fastapi==0.115.0",
    "uvicorn": "uvicorn==0.30.6",
    "httpx": "httpx==0.27.2",
    "multipart": "python-multipart==0.0.12",
    "jwt": "PyJWT==2.9.0",
    "jinja2": "Jinja2==3.1.6",
    "pypdf": "pypdf==5.4.0",
    "email_validator": "email-validator",
}


def log(message: str) -> None:
    print(f"[master] {message}", flush=True)


def run(cmd: List[str], *, check: bool = True, env: Optional[dict] = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, env=env, check=check, text=True, capture_output=True)


def ensure_runtime() -> None:
    for directory in (TMP_DIR, LOG_DIR):
        directory.mkdir(parents=True, exist_ok=True)


def ensure_venv() -> None:
    if VENV_PYTHON.exists():
        return
    log("Creating virtual environment...")
    subprocess.run([sys.executable, "-m", "venv", str(VENV_DIR)], cwd=ROOT, check=True)


def ensure_dependencies() -> None:
    log("Installing or verifying dependencies...")
    env = os.environ.copy()
    env["TMPDIR"] = str(TMP_DIR)
    subprocess.run(
        [str(VENV_PYTHON), "-m", "pip", "install", "--no-cache-dir", "-r", str(REQUIREMENTS_FILE)],
        cwd=ROOT,
        check=True,
        env=env,
    )


def kill_port(port: int) -> None:
    result = subprocess.run(["lsof", "-ti", f"tcp:{port}"], text=True, capture_output=True)
    pids = [pid.strip() for pid in result.stdout.splitlines() if pid.strip()]
    for pid in pids:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except ProcessLookupError:
            continue
    if pids:
        time.sleep(0.3)
    for pid in pids:
        try:
            os.kill(int(pid), 0)
        except ProcessLookupError:
            continue
        os.kill(int(pid), signal.SIGKILL)


def kill_project_processes() -> None:
    log("Stopping existing project processes...")
    for _, _, port in SERVICES:
        kill_port(port)
    pattern = "uvicorn app.services"
    result = subprocess.run(["pgrep", "-f", pattern], text=True, capture_output=True)
    for pid in [value.strip() for value in result.stdout.splitlines() if value.strip()]:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except ProcessLookupError:
            continue


def bootstrap_database() -> None:
    log("Initializing database and demo data...")
    subprocess.run(
        [str(VENV_PYTHON), "-c", "from app.common.db import init_db; init_db(); print('database ready')"],
        cwd=ROOT,
        check=True,
    )


def validate_imports() -> None:
    log("Running import smoke test...")
    script = """
import importlib
modules = [
    'app.common.ai',
    'app.common.db',
    'app.services.ocr_engine.main',
    'app.services.semantic_engine.main',
    'app.services.evaluation_engine.main',
    'app.services.marking_scheme_engine.main',
    'app.services.feedback_engine.main',
    'app.services.plagiarism_engine.main',
    'app.services.audit_engine.main',
    'app.services.input_ingestion.main',
    'app.services.api_gateway.main',
]
for name in modules:
    importlib.import_module(name)
print('imports_ok')
"""
    subprocess.run([str(VENV_PYTHON), "-c", script], cwd=ROOT, check=True)


def service_env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    env["TMPDIR"] = str(TMP_DIR)
    return env


def start_service(name: str, module: str, port: int) -> subprocess.Popen:
    log_path = LOG_DIR / f"{name}.log"
    log_path.write_text("", encoding="utf-8")
    log_file = log_path.open("a", encoding="utf-8")
    process = subprocess.Popen(
        [
            str(VENV_PYTHON),
            "-m",
            "uvicorn",
            module,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "info",
        ],
        cwd=ROOT,
        env=service_env(),
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return process


def tail_log(name: str, limit: int = 4000) -> str:
    log_path = LOG_DIR / f"{name}.log"
    if not log_path.exists():
        return ""
    text = log_path.read_text(encoding="utf-8", errors="ignore")
    return text[-limit:]


def heal_from_log(name: str, log_text: str) -> bool:
    if "Address already in use" in log_text:
        for service_name, _, port in SERVICES:
            if service_name == name:
                kill_port(port)
                return True
    marker = "ModuleNotFoundError: No module named '"
    if marker in log_text:
        missing = log_text.split(marker, 1)[1].split("'", 1)[0]
        package = MODULE_FIXES.get(missing)
        if package:
            log(f"Auto-fixing missing dependency for {name}: {package}")
            env = os.environ.copy()
            env["TMPDIR"] = str(TMP_DIR)
            subprocess.run(
                [str(VENV_PYTHON), "-m", "pip", "install", "--no-cache-dir", package],
                cwd=ROOT,
                check=True,
                env=env,
            )
            return True
    return False


def wait_for_health(service_name: str, port: int, process: subprocess.Popen, retries: int = 2) -> subprocess.Popen:
    url = f"http://127.0.0.1:{port}/health"
    for attempt in range(retries + 1):
        for _ in range(40):
            if process.poll() is not None:
                break
            try:
                with urlopen(url, timeout=2) as response:
                    if response.status == 200:
                        log(f"{service_name} is healthy on port {port}.")
                        return process
            except URLError:
                time.sleep(0.5)
        log_text = tail_log(service_name)
        if process.poll() is None:
            time.sleep(0.5)
            continue
        log(f"{service_name} failed to start. Inspecting logs...")
        if attempt < retries and heal_from_log(service_name, log_text):
            process = start_service(service_name, next(module for name, module, value in SERVICES if name == service_name), port)
            continue
        raise RuntimeError(f"{service_name} failed to start.\n\n{log_text}")
    raise RuntimeError(f"{service_name} never became healthy.")


def start_all_services() -> Dict[str, subprocess.Popen]:
    processes: Dict[str, subprocess.Popen] = {}
    for name, module, port in SERVICES:
        log(f"Starting {name}...")
        process = start_service(name, module, port)
        process = wait_for_health(name, port, process)
        processes[name] = process
    return processes


def show_urls() -> None:
    log("System is live.")
    print("")
    print("Open the platform here:", flush=True)
    print("  http://127.0.0.1:8000", flush=True)
    print("")
    print("Demo accounts:", flush=True)
    print("  admin@checker.local / Admin@123", flush=True)
    print("  teacher@checker.local / Teacher@123", flush=True)
    print("  student@checker.local / Student@123", flush=True)
    print("")


def monitor(processes: Dict[str, subprocess.Popen]) -> None:
    try:
        while True:
            for name, process in processes.items():
                if process.poll() is not None:
                    log(f"{name} stopped unexpectedly. Attempting automatic restart...")
                    restarted = start_service(name, next(module for service, module, _ in SERVICES if service == name), next(port for service, _, port in SERVICES if service == name))
                    restarted = wait_for_health(name, next(port for service, _, port in SERVICES if service == name), restarted)
                    processes[name] = restarted
            time.sleep(2)
    except KeyboardInterrupt:
        log("Shutting down services...")
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
        time.sleep(1)
        for process in processes.values():
            if process.poll() is None:
                process.kill()


def main() -> None:
    ensure_runtime()
    ensure_venv()
    ensure_dependencies()
    kill_project_processes()
    validate_imports()
    bootstrap_database()
    processes = start_all_services()
    show_urls()
    monitor(processes)


if __name__ == "__main__":
    main()
