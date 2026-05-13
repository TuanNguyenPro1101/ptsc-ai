#!/bin/bash

load_demo_env() {
  local root_dir="$1"
  local profile="${2:-}"
  local keychain_item="${ORCA_OPENAI_KEYCHAIN_ITEM:-orca-demo-openai-api-key}"
  local profile_env=""

  if [[ -f "$root_dir/.env" ]]; then
    set -a
    source "$root_dir/.env"
    set +a
  fi

  if [[ -n "$profile" ]]; then
    profile_env="$root_dir/.env.${profile}"
    if [[ -f "$profile_env" ]]; then
      set -a
      source "$profile_env"
      set +a
    fi
  fi

  if [[ -z "${OPENAI_API_KEY:-}" ]] && command -v security >/dev/null 2>&1; then
    local key
    key="$(security find-generic-password -w -s "$keychain_item" 2>/dev/null || true)"
    if [[ -n "$key" ]]; then
      export OPENAI_API_KEY="$key"
    fi
  fi
}
