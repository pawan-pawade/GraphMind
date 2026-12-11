#!/usr/bin/env bash
set +x
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
    printf 'Usage: %s [--store DIRECTORY] [--port PORT]\n' "${0##*/}"
    printf '       %s --demo [--store NEW_DIRECTORY]\n' "${0##*/}"
    printf 'Launch the GraphMind workspace in LLM mode, or run the terminal demo with --demo.\n'
    exit 0
fi

GRAPHMIND_LLM_API_KEY=${GRAPHMIND_LLM_API_KEY:-${OPENAI_API_KEY:-}}
GRAPHMIND_LLM_MODEL=${GRAPHMIND_LLM_MODEL:-${OPENAI_MODEL:-}}
GRAPHMIND_LLM_BASE_URL=${GRAPHMIND_LLM_BASE_URL:-${OPENAI_BASE_URL:-}}

# Read only literal provider settings. Do not execute or export the rest of .env.
assignment='^[[:blank:]]*(export[[:blank:]]+)?(GRAPHMIND_LLM_(API_KEY|MODEL|BASE_URL))[[:blank:]]*=[[:blank:]]*(.*)$'
if [[ -f .env ]]; then
    while IFS= read -r line || [[ -n $line ]]; do
        if [[ $line =~ $assignment ]]; then
            name=${BASH_REMATCH[2]}
            value=${BASH_REMATCH[4]%$'\r'}
            value=${value%"${value##*[![:blank:]]}"}
            case $value in
                \'*\'|\"*\") value=${value:1:-1} ;;
            esac
            if [[ -z ${!name} ]]; then
                printf -v "$name" '%s' "$value"
            fi
        fi
    done < .env
fi

if [[ -z $GRAPHMIND_LLM_API_KEY || -z $GRAPHMIND_LLM_MODEL ]]; then
    printf 'Set GRAPHMIND_LLM_API_KEY and GRAPHMIND_LLM_MODEL in .env or export them before launch.\n' >&2
    if [[ ${1:-} == --demo ]]; then
        exit 1
    fi
    printf 'The workspace will still open. Select OFFLINE in the sidebar to run without a model.\n' >&2
fi

export GRAPHMIND_LLM_API_KEY GRAPHMIND_LLM_MODEL GRAPHMIND_LLM_BASE_URL
if [[ ${1:-} == --demo ]]; then
    shift
    exec uv run --locked python scripts/demo.py "$@" --mode LLM
fi
exec uv run --locked graphmind ui "$@" --mode LLM --init
