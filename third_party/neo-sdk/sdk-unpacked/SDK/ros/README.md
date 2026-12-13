# ROS / ROS 2 里程计、图像与传感器发布

两个独立包使用同一个已安装的 robobaton_sdk；不复制 HTTP 协议，不依赖板内 IPC。发布 /neo/odometry (nav_msgs/Odometry) 和 /neo/source_header (std_msgs/String，原始设备 seq/stamp)。只接收，不启动 VIO、不发布 TF。

## 图像

两个包默认同时订阅 gray_jpeg，发布 /neo/image/compressed（sensor_msgs/CompressedImage）与 /neo/image/source_header（std_msgs/String，原设备 seq/stamp）。图像为 544×640 mono8 JPEG，format 为 mono8; jpeg compressed mono8，无需 OpenCV 或 cv_bridge。依赖 sensor_msgs。同时发布 /neo/imu 和 /neo/camera_info；不发布原始 Image 或 TF。

默认 image_frame=neo_camera_optical，采用 X向右/Y向下/Z向前的光学坐标，不是 IMU 坐标；frame 名字不能代替标定外参。图像 stamp 使用节点启动主机时刻加设备相对时间，原始 header 另发；各 topic 不是原子配对，图像与里程计是独立连接，跨设备融合前仍需独立时钟同步。图像、位姿各保留最新一帧，慢消费者可能丢帧。JPEG 不解码重编码，源帧率模式不承诺固定发布频率。

ROS 1 检查：rostopic hz /neo/image/compressed；ROS 2 检查：ros2 topic hz /neo/image/compressed。可用支持 compressed transport 的图像查看器订阅；不要用普通 Image 订阅器直接读取 CompressedImage。停止相机或断开 USB 后应报错停止，不继续发布旧图像。

## 时间与坐标

header.stamp = 节点启动时固定记录的主机 ROS 时间 + 设备 header.stamp 相对时间。图像、IMU 与里程计共用同一基准，采用整数纳秒相加，不按接收或发布时间重新打戳。这里不扣除首帧设备时间，不改变设备原始时间间隔。原设备时间保留在 /neo/source_header，按 seq 识别原始样本；两个 topic 不是原子配对。有精确多传感器融合需求时，应先实现独立时钟同步，再扩展适配器。实物节点不应使用未运行的模拟 /clock。

默认 neo_world → neo_imu，速度在 neo_imu 系，四元数 x/y/z/w。只改 frame 名字不会执行坐标变换；不能将 neo_imu 改名 base_link 就宣称做过安装补偿。初始 yaw 不是地理 ENU，IMU 轴也不承诺 FLU。

设备不提供 covariance。两个 assumed_*_variance 参数默认 1000000，填 6×6 对角线，是保守示例假设而非估计质量；同时用于位置/角度或线/角速度，单位分别是 m²/rad² 和 (m/s)²/(rad/s)²。正式融合前应按机器人验证并修改适配器，不能把默认值视为实测噪声。null pose/twist/stamp 跳过，不补零。

网络在后台线程读取；图像与里程计只发布最新一条，慢消费者可能丢帧；IMU 使用最多 1000 条的 FIFO 逐条发布。断流后报错退出，不自动续接；源 seq 或时间倒退也退出，用户显式开启新会话。关闭时等待线程最多 0.5 秒，后台 socket 最多等待现有 10 秒读取超时，进程退出不被守护线程阻塞。

## ROS 1

在已有 ROS 1 工作区环境中（例如 Noetic，Python 3），用运行 ROS 节点的同一个 Python 安装 SDK：

~~~sh
python3 -m pip install -e /absolute/path/cv-610-pub/SDK/python
mkdir -p /your/catkin_ws/src
ln -s /absolute/path/cv-610-pub/SDK/ros/ros1/robobaton_neo /your/catkin_ws/src/robobaton_neo
cd /your/catkin_ws
catkin_make
source devel/setup.bash
roscore
~~~

另一终端加载相同环境运行：

~~~sh
rosrun robobaton_neo neo_odometry.py _origin:=http://192.168.11.1
rostopic echo /neo/odometry
~~~

## ROS 2

在已有 ROS 2 环境和工作区中，用相同系统 Python 安装 SDK，避免用不含 rclpy 的虚拟环境：

~~~sh
python3 -m pip install -e /absolute/path/cv-610-pub/SDK/python
mkdir -p /your/ros2_ws/src
ln -s /absolute/path/cv-610-pub/SDK/ros/ros2/robobaton_neo /your/ros2_ws/src/robobaton_neo
cd /your/ros2_ws
colcon build --packages-select robobaton_neo
source install/setup.bash
ros2 run robobaton_neo neo_odometry --ros-args -p origin:=http://192.168.11.1
ros2 topic echo /neo/odometry
~~~

两版参数相同：origin、image_frame、world_frame、imu_frame、assumed_pose_variance、assumed_twist_variance。主机单测覆盖转换及无效数据；ROS 构建、DDS 发现及机器人融合需在对应运行环境验证，不等同实机验收。

如果系统 Python 禁止全局 pip 安装，不要使用强制破坏系统环境的参数。可以不安装 SDK，在运行节点的终端执行 export PYTHONPATH=/absolute/path/cv-610-pub/SDK/python:$PYTHONPATH，仍使用原 ROS 自带 Python 环境。

## IMU 与相机参数（2026-12-10）

现有启动命令即可启用两版节点新增的 topic，无需修改固件：

| Topic | 类型 | 行为 |
| --- | --- | --- |
| /neo/imu | sensor_msgs/Imu | 加速度 m/s²、角速度 rad/s，保留设备轴定义 |
| /neo/imu/source_header | std_msgs/String | 原始设备 seq 和 sec/nanosec；与 IMU topic 非原子配对 |
| /neo/camera_info | sensor_msgs/CameraInfo | 随灰度 JPEG 图像发布，与对应图像使用相同 stamp 和 optical frame |
| /neo/calibration | std_msgs/String | 启动时读取的完整标定 JSON，含模型、外参、时间偏移、噪声参数及 source |

IMU 不估算姿态，orientation_covariance[0]=-1 表示不可用；其余协方差全零表示未知，不是零噪声。不从噪声密度擅自推算测量协方差。
IMU 接收队列最多 1000 条，逐条按顺序发布；队列溢出、源序号缺口/倒退、时间倒退或断流时报错退出。ROS/DDS 下游仍可能因订阅策略或过载丢消息，不保证端到端无损。

CameraInfo 使用自定义 distortion_model=double_sphere，D=[xi,alpha]，K 保存 fx/fy/cx/cy，R 为单位阵，P 全零（未提供校正投影）。ROS 1 为大写 D/K/R/P，ROS 2 为小写 d/k/r/p。
Double Sphere 不等于 plumb_bob 或 equidistant，通用 image_proc/image_geometry 不保证支持；下游必须显式支持 DS。未保存标定（source=default）时 K 全零，按 ROS 约定表示未标定，名义参数仅保留在 /neo/calibration。
只匹配 544×640 灰度图像；分辨率不匹配拒绝发布。不是全分辨率彩色图像的 CameraInfo。

标定在节点启动时读取并冻结；设备更改标定后重启节点。读取失败时启动失败，不静默采用虚构参数。ROS 1 的 /neo/calibration 为 latch；ROS 2 随每个图像重复发布。
不自动发布外参 TF，不重复施加 camera_imu_time_offset_s。header.stamp 按上述固定基准映射；该映射保留设备时间间隔，但不是设备采集时刻的真实 UTC，也不补偿网络延迟或时钟漂移。若设备时间从设备开机累计，映射结果会比节点启动时刻增加该累计时长，可能晚于当前主机时间；跨设备融合及 TF 查询需按此约定处理。节点重启建立新基准；设备时间倒退或断流结束会话，不自动跨重启拼接。无效图像/位姿时间不补值，跳过发布；主机 ROS 时钟尚未启动时拒绝启动节点。

检查：

~~~sh
rostopic hz /neo/imu
rostopic echo -n 1 /neo/camera_info
ros2 topic hz /neo/imu
ros2 topic echo /neo/camera_info --once
python3 SDK/tests/test_ros_sensors.py -v
~~~

主机回归只验证消息转换、标定 HTTP 和队列行为；实际 ROS 运行、DDS 传输及设备连接需另行验收。
