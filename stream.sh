#!/usr/bin/env bash
set -eo pipefail
cd "$(dirname "$0")"
export ROS_DOMAIN_ID=87 ROS_LOCALHOST_ONLY=0 FASTRTPS_DEFAULT_PROFILES_FILE="$HOME/openrua-franka/feedback/loopback.xml"
source /opt/ros/humble/setup.bash
exec /usr/bin/python3 -u stream.py

