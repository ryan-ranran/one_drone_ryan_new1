# RoboBaton Neo 图像接入

只订阅 Neo 的 `gray_jpeg`，不连接 IMU 或 VIO。

## 启动

```bash
sudo docker exec -it ubuntu2204-host bash
cd /workspace/one_drone
source /opt/ros/humble/setup.bash
source install/setup.bash
export RMW_IMPLEMENTATION=rmw_fastrtps_cpp
export ROS_DOMAIN_ID=0
export ROS_LOCALHOST_ONLY=0
ros2 launch robobaton_neo_image image.launch.py
```

## 话题

```text
/neo/image/raw             sensor_msgs/msg/Image，544×640 mono8
/neo/image/compressed      sensor_msgs/msg/CompressedImage
/neo/camera_info           sensor_msgs/msg/CameraInfo，与图像时间戳一致
/neo/image/source_header   std_msgs/msg/String
```

项目算法使用 `/neo/image/raw`。CameraInfo 使用 Neo 标定的
`double_sphere` 模型，`d=[xi, alpha]`，未提供校正投影矩阵；普通
`plumb_bob` 或 `equidistant` 算法不能直接使用。

## 检查

```bash
ros2 topic hz /neo/image/raw
ros2 topic echo /neo/camera_info --once
ros2 topic echo /neo/image/source_header --once
```

## 录包

```bash
ros2 bag record -s sqlite3 \
  -o /workspace/one_drone/ros2_bag/neo_raw \
  /neo/image/raw
```

按 `Ctrl+C` 停止并保存。只录约 10 秒时：

```bash
timeout -s INT 10s ros2 bag record -s sqlite3 \
  -o /workspace/one_drone/ros2_bag/neo_raw_10s \
  /neo/image/raw
```

## 从笔记本复制

```bash
scp -r radxa@192.168.202.5:/home/radxa/docker-workspace/one_drone/ros2_bag/neo_raw_20261213_190340 .
```

若 Neo 网页正打开画面而节点提示 `IMAGE_CONFLICT`，关闭网页画面即可；节点会自动重试。
