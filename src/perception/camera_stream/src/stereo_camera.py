"""Publish full frames from a side-by-side UVC stereo camera."""
from array import array
import time

import cv2
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image


class StereoCamera(Node):
    def __init__(self):
        super().__init__('stereo_camera')
        self.declare_parameter(
            'device',
            '/dev/v4l/by-id/usb-USB_Camera_USB_Camera_01.00.00-video-index0')
        self.declare_parameter('width', 2560)
        self.declare_parameter('height', 800)
        self.declare_parameter('fps', 60.0)
        self.declare_parameter('combined_topic', '/camera/ov9782/combined/image_raw')
        self.declare_parameter('frame_id', 'ov9782_camera')

        device = self.get_parameter('device').value
        self.width = int(self.get_parameter('width').value)
        self.height = int(self.get_parameter('height').value)
        self.fps = float(self.get_parameter('fps').value)
        self.frame_id = self.get_parameter('frame_id').value
        self.published_frames = 0
        self.stats_started_at = time.perf_counter()

        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.publisher = self.create_publisher(
            Image, self.get_parameter('combined_topic').value, qos)
#打开摄像机       
        self.capture = cv2.VideoCapture(device, cv2.CAP_V4L2)
        if not self.capture.isOpened():
            raise RuntimeError(f'cannot open stereo camera {device}; '
                               'check the device path and stop any other user')
#设置MJPG，高度，宽度，帧率
        self.capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
        self.capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        self.capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self.capture.set(cv2.CAP_PROP_FPS, self.fps)
    #检查相机是否接受了我们的画面高度，宽度
        actual_width = int(self.capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_height = int(self.capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        if actual_width != self.width or actual_height != self.height:
            self.capture.release()
            raise RuntimeError(
                f'camera did not accept {self.width}x{self.height}; '
                f'got {actual_width}x{actual_height}')

        self.get_logger().info(
            f'publishing {device} at {self.width}x{self.height}, '
            f'{self.fps:g} fps as full OV9782 frames')

#把画面转换为ros
    @staticmethod
    def image_message(frame, stamp, frame_id):
        message = Image()
        message.header.stamp = stamp
        message.header.frame_id = frame_id
        message.height, message.width = frame.shape[:2]
        message.encoding = 'bgr8'
        message.is_bigendian = False
        message.step = message.width * 3
        message.data = array('B', frame.tobytes())
        return message

    def publish_frame(self):
        read_started_at = time.perf_counter()
        ok, combined = self.capture.read()
        read_finished_at = time.perf_counter()
        if not ok or combined is None:
            self.get_logger().warning('failed to read a camera frame', throttle_duration_sec=2.0)
            return
        if combined.ndim != 3 or combined.shape[2] != 3:
            self.get_logger().error(
                f'unexpected frame shape {combined.shape}; expected a BGR image',
                throttle_duration_sec=2.0)
            return
        stamp = self.get_clock().now().to_msg()
        message = self.image_message(combined, stamp, self.frame_id)
        message_finished_at = time.perf_counter()
        self.publisher.publish(message)
        publish_finished_at = time.perf_counter()

        self.published_frames += 1
        if self.published_frames % 30 == 0:
            elapsed = publish_finished_at - self.stats_started_at
            self.get_logger().info(
                f'camera timing: read={(read_finished_at - read_started_at) * 1000:.1f} ms, '
                f'message={(message_finished_at - read_finished_at) * 1000:.1f} ms, '
                f'publish={(publish_finished_at - message_finished_at) * 1000:.1f} ms, '
                f'average={30 / elapsed:.1f} fps')
            self.stats_started_at = publish_finished_at

    def destroy_node(self):
        self.capture.release()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = StereoCamera()
    try:
        while rclpy.ok():
            node.publish_frame()
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
