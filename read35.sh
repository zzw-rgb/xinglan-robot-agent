#!/usr/bin/env bash
set -eo pipefail
cd -- "$(dirname -- "$0")"
if ! busy=$(/usr/bin/ss -Htn state established dst 172.16.0.2 'and dport != :443'); then
    echo 'FR3 socket inspection failed' >&2;exit 4
fi
if [[ -n "$busy" ]];then echo 'FR3 already connected' >&2;exit 3;fi
exec docker run --rm --read-only --cap-drop=ALL --security-opt=no-new-privileges \
  --mount type=bind,src="$HOME/openrua-franka/feedback/empty",dst=/home/ros/.Xauthority,readonly \
  --tmpfs /dev:rw,nosuid,dev,size=64m --entrypoint /bin/bash --network host \
  --name openrua-ro-fr3-reader --tmpfs /tmp:rw,nosuid,size=128m \
  -v "$PWD/observe35:/reader:ro" "${FRANKA_IMAGE:-franka_ros2:humble}" \
  -c 'source /opt/ros/humble/setup.bash; cd /home/ros/franka_ros2_ws; source install/setup.bash; exec timeout 310 /reader'
