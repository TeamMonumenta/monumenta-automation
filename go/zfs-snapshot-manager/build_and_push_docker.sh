docker build . -f Dockerfile.ubuntu.22.04 -t docker.pkg.github.com/teammonumenta/monumenta-automation/zfs-snapshot-manager-ubuntu-2204 && \
	../../docker/push_image.sh docker.pkg.github.com/teammonumenta/monumenta-automation/zfs-snapshot-manager-ubuntu-2204
