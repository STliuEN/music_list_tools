#!/usr/bin/env bash

set -euo pipefail

project_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
project_python="${project_root}/envs/linux-x86_64/bin/python"

if [[ ! -x "${project_python}" ]]; then
    printf 'The WSL project environment is missing. Run `pnpm run env:deploy` first.\n' >&2
    exit 1
fi

if [[ "${1:-}" == "--" ]]; then
    shift
fi
if [[ $# -lt 1 ]]; then
    printf 'Usage: pnpm run model:download -- HTDemucs4 [--source modelscope|huggingface|hf-mirror]\n' >&2
    exit 2
fi

model_id="$1"
shift
cd "${project_root}"
exec "${project_python}" -m app.separate --download-model "${model_id}" "$@"
