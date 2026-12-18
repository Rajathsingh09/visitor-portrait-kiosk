"""Start the loopback API and Next.js frontend from one command."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from backend.config.environment import PROJECT_ROOT, port


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--production", action="store_true", help="Serve the already built Next.js bundle.")
    args = parser.parse_args()
    root = PROJECT_ROOT
    frontend = root / 'frontend'
    node = shutil.which("node")
    next_cli = frontend / "node_modules" / "next" / "dist" / "bin" / "next"
    if node is None or not next_cli.is_file():
        parser.exit(1, "Install Node.js and run npm ci in frontend first.\n")
    api_port, web_port = port('KIOSK_API_PORT', 8801), port('KIOSK_WEB_PORT', 8800)
    upload_port = port('UPLOAD_PORT', 3100)
    environment = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1",
                   'KIOSK_API_ORIGIN': f'http://127.0.0.1:{api_port}', 'UPLOAD_PORT': str(upload_port),
                   'KIOSK_UPLOAD_ORIGIN': f'http://127.0.0.1:{upload_port}'}
    if args.production:
        manifest = frontend / Path(environment.get('KIOSK_NEXT_DIST_DIR', '.next')) / 'routes-manifest.json'
        if not manifest.is_file():
            parser.exit(1, 'Run npm run build in frontend first.\n')
        rewrites = json.loads(manifest.read_text(encoding='utf-8'))['rewrites']
        destinations = {rule['source']: rule['destination'] for phase in rewrites.values() for rule in phase}
        if (destinations.get('/api/kiosk/:path*') != environment['KIOSK_API_ORIGIN'] + '/api/kiosk/:path*' or
                destinations.get('/api/upload/:path*') != environment['KIOSK_UPLOAD_ORIGIN'] + '/:path*'):
            parser.exit(1, 'Rebuild frontend with KIOSK_API_ORIGIN and KIOSK_UPLOAD_ORIGIN matching the selected ports.\n')
    commands = (
        ([sys.executable, "-m", "uvicorn", "backend.server.api:app", "--host", "127.0.0.1", "--port", str(api_port)], root),
        ([node, str(frontend / 'upload-server' / 'server.mjs')], frontend),
        ([node, str(next_cli), "start" if args.production else "dev", "--hostname", "127.0.0.1", "--port", str(web_port)], frontend),
    )
    processes = []
    try:
        for command, directory in commands:
            env = child_environment(environment, python=directory == root, relay=command[1].endswith('server.mjs'))
            processes.append(subprocess.Popen(command, cwd=directory, env=env))
        print(f'Visitor Kiosk · http://127.0.0.1:{web_port}', flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(.3)
        return next((process.returncode for process in processes if process.returncode is not None), 1) or 1
    except KeyboardInterrupt:
        return 0
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


PROVIDER_KEYS = ('GEMINI_API_KEY', 'GOOGLE_API_KEY', 'OPENAI_API_KEY')
RELAY_SECRETS = ('RELAY_KIOSK_TOKEN', 'RELAY_KIOSK_TOKEN_FILE')


def child_environment(environment, *, python, relay):
    """Provider keys go only to the Python API; the phone relay's kiosk token only to the relay.

    Every other child gets the relay secrets as empty strings on purpose: the API re-reads the project .env at
    import with setdefault, and an empty value already present stops a token there from coming back.
    """
    env = {key: value for key, value in environment.items() if python or key not in PROVIDER_KEYS}
    if not relay:
        env.update({key: '' for key in RELAY_SECRETS})
    return env


if __name__ == "__main__":
    raise SystemExit(main())
