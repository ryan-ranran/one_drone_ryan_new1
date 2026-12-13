import rclpy
import json
from rclpy.node import Node
from builtin_interfaces.msg import Time
from nav_msgs.msg import Odometry
from std_msgs.msg import String
from sensor_msgs.msg import CompressedImage, Imu, CameraInfo
from robobaton_sdk import Device
from robobaton_sdk.ros_adapter import Samples, convert, convert_image, source_header, convert_imu, convert_camera_info, DeviceTime


class NeoOdometry(Node):
    def __init__(self):
        super().__init__('neo_odometry')
        self.device_clock = DeviceTime(self.get_clock().now().nanoseconds)
        for name, default in (
            ('origin', 'http://192.168.11.1'), ('world_frame', 'neo_world'),
            ('imu_frame', 'neo_imu'), ('assumed_pose_variance', 1000000.0),
            ('assumed_twist_variance', 1000000.0),
            ('image_frame', 'neo_camera_optical'),
        ):
            self.declare_parameter(name, default)
        self.calibration = Device(self.get_parameter('origin').value).calibration_parameters()
        self.get_logger().warning('CameraInfo uses custom double_sphere D=[xi,alpha]; no rectified P. Time = node-start host time + device-relative time; no external-clock synchronization.')
        self.camera_publisher = self.create_publisher(CameraInfo, '/neo/camera_info', 1)
        self.calibration_publisher = self.create_publisher(String, '/neo/calibration', 1)
        self.imu_publisher = self.create_publisher(Imu, '/neo/imu', 1000)
        self.imu_headers = self.create_publisher(String, '/neo/imu/source_header', 1000)
        self.imu_samples = Samples(self.get_parameter('origin').value, 'imu')
        self.samples = Samples(self.get_parameter('origin').value)
        self.images = Samples(self.get_parameter('origin').value, 'gray_jpeg')
        self.image_publisher = self.create_publisher(CompressedImage, '/neo/image/compressed', 1)
        self.image_headers = self.create_publisher(String, '/neo/image/source_header', 1)
        self.publisher = self.create_publisher(Odometry, '/neo/odometry', 1)
        self.headers = self.create_publisher(String, '/neo/source_header', 1)
        self.timer = self.create_timer(0.01, self.publish_latest)

    def sensor_stamp(self, sample):
        sec, ns = self.device_clock.split(sample)
        return Time(sec=sec, nanosec=ns)

    def publish_latest(self):
        image = self.images.latest()
        if image is not None and image['header']['stamp'] is not None:
            stamp = self.sensor_stamp(image)
            info = convert_camera_info(self.calibration, CameraInfo(), stamp,
                                       self.get_parameter('image_frame').value, image['config'])
            self.image_publisher.publish(convert_image(
                image, CompressedImage(), stamp,
                self.get_parameter('image_frame').value))
            self.camera_publisher.publish(info)
            self.calibration_publisher.publish(String(data=json.dumps(self.calibration)))
            self.image_headers.publish(String(data=source_header(image)))
        for _ in range(1000):
            sample = self.imu_samples.latest()
            if sample is None:
                break
            self.imu_publisher.publish(convert_imu(sample, Imu(), self.sensor_stamp(sample),
                                                  self.get_parameter('imu_frame').value))
            self.imu_headers.publish(String(data=source_header(sample)))
        sample = self.samples.latest()
        if sample is None or sample['header']['stamp'] is None:
            return
        message = convert(
            sample, Odometry(), self.sensor_stamp(sample),
            self.get_parameter('world_frame').value, self.get_parameter('imu_frame').value,
            float(self.get_parameter('assumed_pose_variance').value),
            float(self.get_parameter('assumed_twist_variance').value),
        )
        if message is not None:
            self.publisher.publish(message)
            self.headers.publish(String(data=source_header(sample)))


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = NeoOdometry()
        rclpy.spin(node)
    finally:
        if node is not None:
            node.samples.close()
            node.images.close()
            node.imu_samples.close()
            node.destroy_node()
        rclpy.shutdown()
