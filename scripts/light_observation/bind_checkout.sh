#!/bin/bash
# Exact inert change set; no new dependency or existing policy alteration.
set -euo pipefail
base=c39598df1c49d944eab4b46d79c52da695f940d7
[ "${GITHUB_EVENT_NAME-}" = push ]
[ "${GITHUB_REF-}" = refs/heads/codex/native-light-reviewed ]
[ "${GITHUB_REPOSITORY-}" = Atridis/yadinassi ]
[ "${GITHUB_REPOSITORY_ID-}" = 359770628 ]
[ "${GITHUB_ACTOR-}" = Atridis ]
[ "${GITHUB_ACTOR_ID-}" = 30860798 ]
[ "${GITHUB_TRIGGERING_ACTOR-}" = Atridis ]
[ "${GITHUB_RUN_ATTEMPT-}" = 1 ]
head=$(git rev-parse --verify HEAD)
[ "$head" = "${GITHUB_SHA-}" ]
[ "$base" = "$(git rev-parse --verify HEAD^)" ]
# --pretty ensures a merge cannot masquerade as a single child.
[ "$(git show -s --pretty=%P HEAD)" = "$base" ]
[ -z "$(git status --porcelain)" ]
actual=$(git diff --no-renames --name-status "$base" "$head")
expected=$(printf 'A\t%s\n' \
  .github/workflows/native-1c-light-observation.yml \
  scripts/light_observation/bind_checkout.sh \
  scripts/light_observation/light_behavior.bsl \
  scripts/light_observation/observe_client.sh \
  scripts/light_observation/observe_host.py \
  scripts/light_observation/observe_runtime.py \
  scripts/light_observation/packet.py \
  scripts/light_observation/stage_container.py)
[ "$actual" = "$expected" ]
