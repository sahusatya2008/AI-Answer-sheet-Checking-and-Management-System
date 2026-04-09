from __future__ import annotations

import signal
import subprocess
import sys
import time


SERVICES = [
    ("gateway", "app.services.api_gateway.main:app", "8000"),
    ("input_ingestion", "app.services.input_ingestion.main:app", "8001"),
    ("ocr_engine", "app.services.ocr_engine.main:app", "8002"),
    ("semantic_engine", "app.services.semantic_engine.main:app", "8003"),
    ("evaluation_engine", "app.services.evaluation_engine.main:app", "8004"),
    ("marking_scheme_engine", "app.services.marking_scheme_engine.main:app", "8005"),
    ("feedback_engine", "app.services.feedback_engine.main:app", "8006"),
    ("plagiarism_engine", "app.services.plagiarism_engine.main:app", "8007"),
    ("audit_engine", "app.services.audit_engine.main:app", "8008"),
]


def main() -> None:
    processes: list[subprocess.Popen[str]] = []
    stopped = False
    print("Starting AI Answer Sheet Checker services...")
    for name, app_path, port in SERVICES:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                app_path,
                "--host",
                "127.0.0.1",
                "--port",
                port,
            ]
        )
        processes.append(process)
        print(f"  - {name} on http://127.0.0.1:{port}")
        time.sleep(0.35)

    def shutdown(*_: object) -> None:
        nonlocal stopped
        if stopped:
            raise SystemExit(0)
        stopped = True
        print("\nStopping services...")
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        while True:
            for process in processes:
                if process.poll() is not None:
                    raise SystemExit(f"A service stopped unexpectedly with exit code {process.returncode}.")
            time.sleep(1)
    finally:
        if not stopped:
            shutdown()


if __name__ == "__main__":
    main()
