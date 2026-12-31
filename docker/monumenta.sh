#!/bin/bash

check_var() {
	var="$1"

	if [[ "${!var} " == " " ]]; then
		echo "${var} environment variable must be set"
		exit 1
	fi
}

check_var SERVER_DIR
check_var JAVA_JAR
check_var JAVA_MEM
# Optional argument
# JAVA_ARG - Argument for Java
# PAPER_ARG - Argument for Paper
# MALLOC_ARENA_MAX - glibc malloc arenas (default 2)

if [[ ! -d "$SERVER_DIR" ]]; then
	echo "SERVER_DIR='$SERVER_DIR' does not exist!"
	exit 1
fi

args="-Xmx$JAVA_MEM -Xms$JAVA_MEM"

# If JAVA_LARGE_PAGES variable is not empty, use hugepages
if [[ "$JAVA_LARGE_PAGES " != " " ]]; then
	args="$args -XX:LargePageSizeInBytes=2M -XX:+UseLargePages"
fi

# Remaining standard arguments
args="$args -XX:+UseG1GC -XX:+ParallelRefProcEnabled -XX:MaxGCPauseMillis=200 -XX:+UnlockExperimentalVMOptions -XX:+DisableExplicitGC -XX:+AlwaysPreTouch -XX:G1NewSizePercent=30 -XX:G1MaxNewSizePercent=40 -XX:G1HeapRegionSize=8M -XX:G1ReservePercent=20 -XX:G1HeapWastePercent=5 -XX:G1MixedGCCountTarget=4 -XX:InitiatingHeapOccupancyPercent=15 -XX:G1MixedGCLiveThresholdPercent=90 -XX:G1RSetUpdatingPauseTimePercent=5 -XX:SurvivorRatio=32 -XX:+PerfDisableSharedMem -XX:MaxTenuringThreshold=1 -Dusing.aikars.flags=https://mcflags.emc.gs -Daikars.new.flags=true -Dlog4j2.formatMsgNoLookups=true -XX:-UseBASE64Intrinsics -XX:TrimNativeHeapInterval=300000"

# All servers on a host share one spark folder. Without this, spark's temporary files go there too, and each server
# that starts deletes them, which breaks profiles that others are recording.
args="$args -Dspark.useOsTmpDir=true"

export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"

cd "$SERVER_DIR"
echo "Executing:"
echo MALLOC_ARENA_MAX=$MALLOC_ARENA_MAX java $args $JAVA_ARG -jar "$JAVA_JAR" $PAPER_ARG
exec java $args $JAVA_ARG -jar "$JAVA_JAR" $PAPER_ARG
