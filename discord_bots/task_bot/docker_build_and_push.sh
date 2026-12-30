#!/bin/bash

docker build . -t ghcr.io/teammonumenta/monumenta-automation/monumenta-task-bot && ../../docker/push_image.sh ghcr.io/teammonumenta/monumenta-automation/monumenta-task-bot
