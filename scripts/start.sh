#!/usr/bin/env bash

set -euo pipefail

if [[ ! -t 0 || ! -t 1 ]]; then
    printf '`pnpm start` opens an interactive shell and requires a terminal.\n' >&2
    exit 2
fi

project_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
project_python="${project_root}/envs/linux-x86_64/bin/python"

if [[ ! -x "${project_python}" ]]; then
    printf 'The WSL project environment is missing. Run `pnpm run env:deploy` first.\n' >&2
    exit 1
fi

cd "${project_root}"
source "${project_root}/scripts/project_env.sh"

printf '\nProject shell is ready. Python: %s\n' "$(command -v python)"
printf 'Use `python scripts/doctor.py` to inspect the environment; type `exit` to leave.\n\n'
exec bash --noprofile --norc -i
