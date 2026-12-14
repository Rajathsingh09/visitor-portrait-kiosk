#!/bin/bash
set -e
cd -- "$(dirname -- "$0")"
bash setup-device.sh
printf '\nSetup finished. Press Return to close.\n'
read -r
