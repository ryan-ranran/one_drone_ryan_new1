#!/usr/bin/env bash
set -euo pipefail

usage='用法: bash scripts/vio_bag.sh {record [输出目录]|play 包目录 [倍率]}'

if [[ $# -lt 1 ]]; then
    echo "$usage" >&2
    exit 2
fi

topics=(
    /camera/camera/infra1/image_rect_raw
    /camera/camera/infra2/image_rect_raw
    /camera/camera/imu
)

case "$1" in
    record)
        output=${2:-flight_bags/vio_raw_$(date +%Y%m%d_%H%M%S)}
        mkdir -p "$(dirname "$output")"
        if [[ -e "$output" ]]; then
            echo "输出目录已存在：$output" >&2
            exit 1
        fi
        exec ros2 bag record -s sqlite3 -o "$output" "${topics[@]}"
        ;;
    play)
        [[ $# -ge 2 ]] || { echo "$usage" >&2; exit 2; }
        bag=$2
        rate=${3:-1.0}
        [[ -f "$bag/metadata.yaml" ]] || {
            echo "不是有效的 ROS 2 包目录：$bag" >&2
            exit 1
        }
        exec ros2 bag play "$bag" --rate "$rate"
        ;;
    *)
        echo "$usage" >&2
        exit 2
        ;;
esac
