# The self-hosted runners' image (docs/develop.md, "Self-hosted runners"): GitHub's own runner image plus what
# .github/workflows/check.yml's jobs use that a hosted ubuntu-latest has and this image lacks. Built locally by
# tools/runners/install, never pushed. Python 3.12, Node and Bun still come from each job's own setup-* step.
#
# Bump RUNNER_VERSION from https://github.com/actions/runner/releases (a runner this much behind updates itself at its
# start, which only costs seconds; GitHub stops a runner that is much older). Then run tools/runners/install again.
ARG RUNNER_VERSION=2.338.2
FROM ghcr.io/actions/actions-runner:${RUNNER_VERSION}

USER root
ENV DEBIAN_FRONTEND=noninteractive

# build tools and the usual command-line tools the tests call; Python for the steps that run before setup-python.
# No python3-dev: it brings the system libpython3.12 shared library, and the tests run setup-python's Python under `env -i`
# (no LD_LIBRARY_PATH), which then loads that library, a different patch version, and crashes (exit -11). GitHub's image has none.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential pkg-config libssl-dev make python3 python3-venv python3-pip \
        ca-certificates wget gnupg xz-utils zip rsync tmux lsof procps psmisc iproute2 netcat-openbsd socat \
        openssh-client sqlite3 ripgrep shellcheck strace fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# Chrome, for the demo checks (web/demo/tap-check.ts's chrome() finds /usr/bin/google-chrome)
RUN wget -q -O /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
    && apt-get update && apt-get install -y --no-install-recommends /tmp/chrome.deb \
    && rm -rf /tmp/chrome.deb /var/lib/apt/lists/*

# the GitHub CLI (`check` reads its run's jobs with it), from GitHub's own apt repository
RUN mkdir -p -m 755 /etc/apt/keyrings \
    && wget -q -O /etc/apt/keyrings/githubcli-archive-keyring.gpg https://cli.github.com/packages/githubcli-archive-keyring.gpg \
    && chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list \
    && apt-get update && apt-get install -y --no-install-recommends gh \
    && rm -rf /var/lib/apt/lists/*

# the base image's working folder is the runner's own (its WORKDIR), so these paths are relative to it
# runner keeps passwordless sudo (steps that apt-get install), but not the `sudo` group: Ubuntu's /etc/bash.bashrc prints a
# "To run a command as administrator" hint to every interactive bash of a user in that group, into the tests' output
RUN gpasswd -d runner sudo \
    && echo 'runner ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/runner && chmod 440 /etc/sudoers.d/runner

# The tool cache where GitHub's own images keep it. setup-python's Python is built with its library folder baked in as an
# rpath (/opt/hostedtoolcache/Python/<v>/x64/lib); anywhere else it finds libpython only through LD_LIBRARY_PATH, which
# the tests drop (`env -i`): "cannot open shared object file", or a system libpython of another patch version.
ENV AGENT_TOOLSDIRECTORY=/opt/hostedtoolcache
RUN mkdir -p /opt/hostedtoolcache && chown runner:docker /opt/hostedtoolcache

COPY --chown=runner:docker entrypoint.sh job-started-hook.sh ./
RUN chmod 755 ./entrypoint.sh ./job-started-hook.sh

USER runner
ENTRYPOINT ["./entrypoint.sh"]
