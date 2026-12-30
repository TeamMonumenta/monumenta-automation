#!/bin/bash
# Usage: push_image.sh <image>
#
# Pushes a freshly built image as latest, and under a tag with its commit and date. To go back to an
# older build, put that tag in the deployment.

if [[ $# -ne 1 ]]; then
	echo "Usage: $0 <image>" >&2
	exit 1
fi

image="$1"
version="$(git describe --always --dirty)-$(date '+%Y%m%d-%H%M%S')"

docker tag "$image" "$image:$version" && \
	docker push "$image:$version" && \
	docker push "$image:latest" && \
	echo "Pushed $image:$version"
