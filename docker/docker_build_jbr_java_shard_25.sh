#!/bin/bash

docker build .. --file java-shard-25-jbr.Dockerfile -t ghcr.io/teammonumenta/monumenta-automation/monumenta-java-jbr-shard-25 --build-arg USERNAME=epic --build-arg UID=1000 --build-arg GID=1000 && ./push_image.sh ghcr.io/teammonumenta/monumenta-automation/monumenta-java-jbr-shard-25
