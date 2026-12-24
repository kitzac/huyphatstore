import subprocess
import sys
import time
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
MANAGE_PY = BASE_DIR / "manage.py"
DEFAULT_ADDRESS = "127.0.0.1:8000"


def stop_process(process):
    if process.poll() is not None:
        return

    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def main(server_args=None):
    poller = subprocess.Popen(
        [sys.executable, str(MANAGE_PY), "poll_sepay_bridge"],
        cwd=BASE_DIR,
    )
    try:
        time.sleep(1)
        if poller.poll() is not None:
            raise RuntimeError(
                "SePay polling stopped during startup. Check the bridge settings "
                "and the polling output above."
            )

        import os

        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "huyphatstore.settings")
        import django

        django.setup()

        from django.core.management import call_command

        server_args = server_args if server_args is not None else sys.argv[1:]
        server_args = server_args or [DEFAULT_ADDRESS]
        print(
            "Starting Django and SePay polling together. "
            "Press Ctrl+C to stop both.",
            flush=True,
        )
        call_command("runserver", *server_args, use_reloader=False)
    finally:
        stop_process(poller)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
