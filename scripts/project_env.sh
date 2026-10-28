#!/usr/bin/env bash

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    printf '%s\n' 'Source this file from Bash: . scripts/project_env.sh' >&2
    exit 2
fi

_music_tools_root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)" || return 1
_music_tools_python="${_music_tools_root}/envs/linux-x86_64/bin/python"

if [[ ! -x "${_music_tools_python}" ]]; then
    printf 'Project Python is missing: %s\n' "${_music_tools_python}" >&2
    unset _music_tools_root _music_tools_python
    return 1
fi

if ! PYTHONDONTWRITEBYTECODE=1 "${_music_tools_python}" "${_music_tools_root}/scripts/bootstrap.py" --verify; then
    unset _music_tools_root _music_tools_python
    return 1
fi

_music_tools_install_record="${_music_tools_root}/tooling/ffmpeg/linux-x86_64/.music_tools_install.json"
_music_tools_ffmpeg_relative="$(PYTHONDONTWRITEBYTECODE=1 "${_music_tools_python}" -c 'import json, pathlib, sys; print(json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))["ffmpeg"]["path"])' "${_music_tools_install_record}")" || {
    unset _music_tools_root _music_tools_python
    return 1
}
_music_tools_ffprobe_relative="$(PYTHONDONTWRITEBYTECODE=1 "${_music_tools_python}" -c 'import json, pathlib, sys; print(json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))["ffprobe"]["path"])' "${_music_tools_install_record}")" || {
    unset _music_tools_root _music_tools_python _music_tools_ffmpeg_relative
    return 1
}

export VIRTUAL_ENV="${_music_tools_root}/envs/linux-x86_64"
export FFMPEG_BINARY="${_music_tools_root}/${_music_tools_ffmpeg_relative}"
export FFPROBE_BINARY="${_music_tools_root}/${_music_tools_ffprobe_relative}"
export TMPDIR="${_music_tools_root}/cache/tmp"
export TEMP="${TMPDIR}"
export TMP="${TMPDIR}"
export PIP_CACHE_DIR="${_music_tools_root}/cache/pip"
export HF_HOME="${_music_tools_root}/cache/huggingface"
export HUGGINGFACE_HUB_CACHE="${_music_tools_root}/cache/huggingface/hub"
export MODELSCOPE_CACHE="${_music_tools_root}/cache/modelscope"
export TORCH_HOME="${_music_tools_root}/cache/torch"
export TORCHINDUCTOR_CACHE_DIR="${_music_tools_root}/cache/torch-inductor"
export TORCH_EXTENSIONS_DIR="${_music_tools_root}/cache/torch-extensions"
export TRITON_CACHE_DIR="${_music_tools_root}/cache/triton"
export CUDA_CACHE_PATH="${_music_tools_root}/cache/cuda"
export XDG_CACHE_HOME="${_music_tools_root}/cache/xdg"
export XDG_CONFIG_HOME="${_music_tools_root}/cache/xdg/config"
export XDG_DATA_HOME="${_music_tools_root}/cache/xdg/data"
export XDG_STATE_HOME="${_music_tools_root}/cache/xdg/state"
export PYMSS_USER_MODELS="${_music_tools_root}/models/user_models.json"
export PYMSS_PLUGINS_DIR="${_music_tools_root}/state/pymss-plugins"
export PYTHONPYCACHEPREFIX="${_music_tools_root}/cache/pycache"
_music_tools_library_dirs="${_music_tools_root}/tooling/ffmpeg/linux-x86_64/lib:${_music_tools_root}/tooling/ffmpeg/linux-x86_64/lib64"
if [[ -n "${LD_LIBRARY_PATH:-}" ]]; then
    _music_tools_library_dirs="${_music_tools_library_dirs}:${LD_LIBRARY_PATH}"
fi
export LD_LIBRARY_PATH="${_music_tools_library_dirs}"

case ":${PATH}:" in
    *":${VIRTUAL_ENV}/bin:"*) ;;
    *) PATH="${VIRTUAL_ENV}/bin:${PATH}" ;;
esac
case ":${PATH}:" in
    *":$(dirname -- "${FFMPEG_BINARY}"):"*) ;;
    *) PATH="$(dirname -- "${FFMPEG_BINARY}"):${PATH}" ;;
esac
export PATH

printf 'Project environment active for this shell: %s\n' "${_music_tools_root}"
printf 'Python: %s\n' "${_music_tools_python}"
printf 'FFmpeg: %s\n' "${FFMPEG_BINARY}"
unset _music_tools_root _music_tools_python _music_tools_ffmpeg_relative _music_tools_ffprobe_relative _music_tools_library_dirs _music_tools_install_record
