#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")"
umask 077
unset PYTHONPATH VIRTUAL_ENV PYTHONHOME
export LP_NUM_THREADS=4
exec .venv/bin/python console.py "$@" 2>console.log

