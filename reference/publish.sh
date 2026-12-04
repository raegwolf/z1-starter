#!/bin/sh
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "${Z1_BOOTSTRAP_PYTHON:-python3}" "$here/../tools/publish.py" "$here" "$@"
