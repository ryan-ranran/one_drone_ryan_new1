#!/usr/bin/env bash
set -eo pipefail

container=ubuntu2204-host
usage='用法: bash scripts/drone.sh {start|shell|takeoff|land}'

if [[ $# -ne 1 ]]; then
    echo "$usage" >&2
    exit 2
fi
case "$1" in
    start|shell|takeoff|land) action=$1 ;;
    *) echo "$usage" >&2; exit 2 ;;
esac

if ! state=$(sudo docker inspect --format '{{.State.Status}}' "$container"); then
    echo "无法检查容器 $container，请检查 sudo 和 Docker。" >&2
    exit 1
fi

if [[ "$action" == start && ( "$state" == created || "$state" == exited ) ]]; then
    echo "正在启动容器 $container，请稍候……"
    sudo docker start "$container" >/dev/null
fi

if [[ "$action" == start ]]; then
    for ((attempt=0; attempt<60; attempt++)); do
        if ! state=$(sudo docker inspect --format '{{.State.Status}}' "$container"); then
            echo "无法检查容器 $container 的状态。" >&2
            exit 1
        fi
        [[ "$state" == running ]] && break
        if [[ "$state" != restarting && "$state" != created ]]; then
            echo "容器未能运行，当前状态：$state" >&2
            exit 1
        fi
        sleep 1
    done
fi

if [[ "$state" != running ]]; then
    echo "容器未运行（状态：$state）；请先启动算法并检查是否就绪。" >&2
    exit 1
fi

tty=()
if [[ -t 0 && -t 1 ]]; then
    tty=(-it)
fi

exec sudo docker exec "${tty[@]}" "$container" bash -c '
    set -eo pipefail
    cd /workspace/one_drone
    source /opt/ros/humble/setup.bash
    source install/setup.bash
    export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
    export ROS_DOMAIN_ID=0
    export ROS_LOCALHOST_ONLY=0

    case "$1" in
        start) exec ros2 launch bringup startup.launch.py ;;
        shell) exec bash ;;
        takeoff|land) exec ros2 service call "/$1" std_srvs/srv/Trigger "{}" ;;
    esac
' bash "$action"
