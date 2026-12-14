"""Local configuration only. Loading a .env file never executes its contents."""
import os
from pathlib import Path
import re

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def load_env(path=None, environ=None):
    """Read simple KEY=value entries; the process environment always takes precedence."""
    environ = os.environ if environ is None else environ
    path = Path(path) if path else PROJECT_ROOT / '.env'
    if not path.is_file():
        return
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, separator, value = line.partition('=')
        key, value = key.strip(), value.strip()
        if not separator or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
            raise ValueError(f'Invalid .env entry on line {number}; use KEY=value.')
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        environ.setdefault(key, value)


def project_path(value, default):
    path = Path(value).expanduser() if value else PROJECT_ROOT / default
    return path.resolve() if path.is_absolute() else (PROJECT_ROOT / path).resolve()


def port(name, default):
    number = int(os.environ.get(name, default))
    if not 1 <= number <= 65535:
        raise ValueError(f'{name} must be a TCP port between 1 and 65535.')
    return number


load_env()
