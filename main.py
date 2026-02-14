import os
import sys
import time
import signal
import subprocess

BROKER_HOST = os.getenv("BROKER_HOST", "localhost")
BROKER_PORT = int(os.getenv("BROKER_PORT", "1883"))

ALGO_FILE = os.getenv("ALGO_FILE", "algo_client.py")

def _python_exe() -> str:
    return sys.executable or "python3"

def start_algo() -> subprocess.Popen:
    cmd = [
        _python_exe(),
        ALGO_FILE,
    ]
    env = os.environ.copy()
    env["BROKER_HOST"] = BROKER_HOST
    env["BROKER_PORT"] = str(BROKER_PORT)

    return subprocess.Popen(
        cmd,
        env=env,
        stdout=sys.stdout,
        stderr=sys.stderr,
        stdin=subprocess.DEVNULL,
    )

def main() -> None:
    algo_proc = None

    def shutdown(*_args):
        nonlocal algo_proc
        if algo_proc and algo_proc.poll() is None:
            try:
                algo_proc.terminate()
                algo_proc.wait(timeout=3)
            except Exception:
                try:
                    algo_proc.kill()
                except Exception:
                    pass
        print("Service stopped")

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    algo_proc = start_algo()
    print("System started")

    try:
        while True:
            rc = algo_proc.poll()
            if rc is not None:
                print(f"Service stopped (algo exited: {rc})")
                break
            time.sleep(0.5)
    finally:
        shutdown()

if __name__ == "__main__":
    main()
