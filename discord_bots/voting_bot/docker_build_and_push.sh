#!/bin/bash

docker build . -t ghcr.io/teammonumenta/monumenta-automation/voting-bot && ../../docker/push_image.sh ghcr.io/teammonumenta/monumenta-automation/voting-bot
