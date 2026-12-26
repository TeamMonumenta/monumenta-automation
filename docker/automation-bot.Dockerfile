# syntax=docker/dockerfile:1

# pypy and redis-cli come from exact tags so rebuilds are repeatable; Dependabot proposes updates.
# pypy's ssl module links the system OpenSSL. The bookworm build works with Ubuntu 24.04's 3.0,
# the trixie one needs 3.3.
FROM pypy:3.11-7.3.23-slim-bookworm AS pypy
FROM redis:7.4.12 AS redis

# Builds wheels for both interpreters, so the final image needs no compiler
FROM ubuntu:24.10 AS wheels
ENV PIP_BREAK_SYSTEM_PACKAGES=true
RUN apt-get update && \
	apt-get install -y --no-install-recommends build-essential ca-certificates libyaml-dev python3-dev python3-pip && \
	rm -rf /var/lib/apt/lists/*
COPY --from=pypy /opt/pypy /opt/pypy
RUN --mount=type=bind,source=docker/automation-bot-requirements.txt,target=/requirements.txt \
	pip3 wheel --no-cache-dir -r /requirements.txt -w /wheels/cpython && \
	/opt/pypy/bin/pypy3 -m pip wheel --no-cache-dir -r /requirements.txt -w /wheels/pypy

FROM ubuntu:24.10

# Check for mandatory build arguments
ARG USERNAME
ARG UID
ARG GID
RUN : "${USERNAME:?'USERNAME' argument needs to be set and non-empty.}"
RUN : "${UID:?'UID' argument needs to be set and non-empty.}"
RUN : "${GID:?'GID' argument needs to be set and non-empty.}"

ENV USERHOME=/home/$USERNAME

ENV PIP_BREAK_SYSTEM_PACKAGES=true

RUN apt-get update && \
	apt-get upgrade -y && \
	apt-get install -y --no-install-recommends ca-certificates git libgdbm6t64 libsqlite3-0 libyaml-0-2 lz4 mariadb-client netcat-openbsd pigz python3 python3-pip rsync zip && \
	rm -rf /var/lib/apt/lists/*

RUN userdel --remove ubuntu && \
	groupadd -g $GID $USERNAME && \
	# NOTE! -l flag prevents creation of gigabytes of sparse log file for some reason
	useradd -lms /bin/bash -u $UID -g $GID $USERNAME

COPY --from=redis /usr/local/bin/redis-cli /usr/local/bin/redis-cli
# Only pypy3 and pypy go on the PATH; /opt/pypy/bin also has python and pip, which would shadow the system ones
COPY --from=pypy /opt/pypy /opt/pypy
RUN ln -s /opt/pypy/bin/pypy3 /usr/local/bin/pypy3 && \
	ln -s /opt/pypy/bin/pypy /usr/local/bin/pypy

# The same packages for both interpreters, so any script runs under either
RUN --mount=type=bind,source=docker/automation-bot-requirements.txt,target=/requirements.txt \
	--mount=type=bind,from=wheels,source=/wheels,target=/wheels \
	pip3 install --no-cache-dir --no-index --find-links /wheels/cpython -r /requirements.txt && \
	pypy3 -m pip install --no-cache-dir --no-index --find-links /wheels/pypy -r /requirements.txt

USER $USERNAME

RUN git config --global user.name "Automation Bot" && \
	git config --global user.email "monumentammo@gmail.com"

ENV PYTHONIOENCODING=UTF-8

COPY quarry $USERHOME/MCEdit-And-Automation/quarry
COPY rust/bin $USERHOME/MCEdit-And-Automation/rust/bin
COPY discord_bots $USERHOME/MCEdit-And-Automation/discord_bots
COPY utility_code $USERHOME/MCEdit-And-Automation/utility_code
COPY tests $USERHOME/MCEdit-And-Automation/tests

WORKDIR $USERHOME/MCEdit-And-Automation

RUN --mount=type=bind,source=docker/automation-bot-check.py,target=/tmp/check.py \
	python3 /tmp/check.py && \
	pypy3 /tmp/check.py && \
	redis-cli --version

CMD ["./discord_bots/automation_bot/automation_bot.py"]
