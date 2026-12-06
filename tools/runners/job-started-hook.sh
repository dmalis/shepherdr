#!/usr/bin/env bash
# The runner's job-started hook (ACTIONS_RUNNER_HOOK_JOB_STARTED, set by entrypoint.sh): the runner runs this on the job it
# was just given, before a step or a checkout, and fails the job on a non-zero exit. It is the rule the workflow files
# can't be: a pull request's workflow file is read from the pull request itself, so a fork could rewrite its `runs-on` and
# ask for these runners. The event below is GitHub's own, not the pull request's text. Allowed: a push, a schedule or a
# manual run of this repo (each needs write access), and a pull request whose head is a branch of this same repo. Anything
# else, or anything this can't read, is refused (fails closed).
set -u
refuse() { echo "::error::refused on this runner: $*. It takes only this repo's pushes, schedules, manual runs and pull requests from its own branches."; exit 1; }

case "${GITHUB_EVENT_NAME:-}" in
  push | schedule | workflow_dispatch) exit 0 ;;
  pull_request) ;;
  *) refuse "the event is \"${GITHUB_EVENT_NAME:-}\"" ;;
esac

[ -r "${GITHUB_EVENT_PATH:-}" ] || refuse "no event payload to read"
head=$(jq -r '.pull_request.head.repo.full_name // empty' "$GITHUB_EVENT_PATH") || refuse "the event payload doesn't parse"
base=$(jq -r '.repository.full_name // empty' "$GITHUB_EVENT_PATH") || refuse "the event payload doesn't parse"
[ -n "$head" ] && [ -n "$base" ] && [ "$head" = "$base" ] && [ "$base" = "${GITHUB_REPOSITORY:-}" ] ||
  refuse "the pull request's head is \"${head:-unknown}\", not a branch of ${GITHUB_REPOSITORY:-this repo}"
