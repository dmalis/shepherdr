#!/usr/bin/env bash
# The runner image's entry (tools/runners/Dockerfile): reads one registration token from standard input, registers an
# ephemeral runner for RUNNER_REPO and runs it. The runner takes one job, then unregisters and this container ends; the
# supervisor (tools/runners/supervisor) starts the next one with a new token.
set -eu
IFS= read -r token || true
[ -n "$token" ] || { echo "entrypoint: no registration token on standard input" >&2; exit 64; }
: "${RUNNER_REPO:?}" "${RUNNER_NAME:?}" "${RUNNER_LABELS:?}"
./config.sh --unattended --ephemeral --replace \
  --url "https://github.com/$RUNNER_REPO" --token "$token" \
  --name "$RUNNER_NAME" --labels "$RUNNER_LABELS" --work _work
unset token
# the hook refuses any job that isn't this repo's own (job-started-hook.sh): the rule a pull request can't rewrite
ACTIONS_RUNNER_HOOK_JOB_STARTED=$PWD/job-started-hook.sh
export ACTIONS_RUNNER_HOOK_JOB_STARTED
exec ./run.sh
