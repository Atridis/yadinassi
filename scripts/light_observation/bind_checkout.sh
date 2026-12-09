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
# A single owner-approved follow-up on the already reviewed machine route.
reviewed=423e28610e899e9c5ff31d43786ea980ad2ab117
[ "$(git show -s --pretty=%P HEAD)" = "$reviewed" ]
[ "$(git rev-parse "$reviewed^{tree}")" = d0291980b6b1f49b7a044db81c796b2155dcced6 ]
[ -z "$(git status --porcelain)" ]
actual=$(git diff --no-renames --name-status "$reviewed" "$head")
expected=$(printf 'M\t%s\n' \
    scripts/light_observation/bind_checkout.sh \
    scripts/light_observation/light_behavior.bsl \
    scripts/light_observation/observe_host.py \
    scripts/light_observation/observe_runtime.py \
    scripts/light_observation/packet.py)
[ "$actual" = "$expected" ]
