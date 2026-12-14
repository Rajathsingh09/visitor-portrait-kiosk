#!/bin/bash
cd -- "$(dirname -- "$0")"
exec .venv/bin/python local_studio.py
