import os
import sys
from pathlib import Path
from time import monotonic

import cv2
import numpy as np
import rclpy
from builtin_interfaces.msg import Time
from rclpy.node import Node
from rclpy._rclpy_pybind11 import RCLError
from sensor_msgs.msg import CameraInfo, CompressedImage, Image
from std_msgs.msg import String

#1.导入SDK
DEFAULT_SDK_PYTHON = (
    '/workspace/one_drone/third_party/neo-sdk/'
    'sdk-unpacked/SDK/python'
)


def _load_sdk():
    sdk_python = Path(
        os.environ.get('NEO_SDK_PYTHON', DEFAULT_SDK_PYTHON)
    ).resolve()
    if not (sdk_python / 'robobaton_sdk').is_dir():
        raise RuntimeError(
            'RoboBaton SDK not found. Set NEO_SDK_PYTHON to the directory '
            f'containing robobaton_sdk (checked {sdk_python}).'
        )
    sys.path.insert(0, str(sdk_python))


_load_sdk()

from robobaton_sdk import Device, client as sdk_client  # noqa: E402
from robobaton_sdk.ros_adapter import (  # noqa: E402
    DeviceTime,
    Samples,
    convert_camera_info,
    convert_image,
    source_header,
)

#2.为这个SDK打个补丁，下面这个是原版,主要是把frame_rate_mode由source改为fixed
"""
def validate_gray_jpeg_config(value):
    expected={'encoding':'jpeg','pixel_format':'mono8','width':544,'height':640,'quality':90,'frame_rate_mode':'source'}
    if not isinstance(value,dict) or value!=expected or any(type(value[k]) is not type(v) for k,v in expected.items()):raise ValueError('Invalid JPEG gray config')
    return value
"""
def validate_gray_jpeg_config(value):
    base = {
        'encoding': 'jpeg',
        'pixel_format': 'mono8',
        'width': 544,
        'height': 640,
        'quality': 90,
        'frame_rate_mode': value.get('frame_rate_mode')
        if isinstance(value, dict)
        else None,
    }
    if not isinstance(value, dict):
        raise ValueError('Invalid JPEG gray config')
    if any(
        type(value.get(key)) is not type(expected)
        or value.get(key) != expected
        for key, expected in base.items()
    ):
        raise ValueError('Invalid JPEG gray config')

    mode = value['frame_rate_mode']
    if mode == 'source':
        expected_keys = set(base)
    elif mode == 'fixed':
        expected_keys = set(base) | {'fps', 'sequence_step'}
        if (
            type(value.get('fps')) is not int
            or value['fps'] <= 0
            or type(value.get('sequence_step')) is not int
            or value['sequence_step'] <= 0
        ):
            raise ValueError('Invalid JPEG gray fixed-rate config')
    else:
        raise ValueError('Invalid JPEG gray frame-rate mode')

    if set(value) != expected_keys:
        raise ValueError('Unexpected JPEG gray config fields')
    return value


sdk_client.validate_gray_jpeg_config = validate_gray_jpeg_config


class NeoImage(Node):
    def __init__(self):
        super().__init__('neo_image')
        self.declare_parameter('origin', 'http://192.168.11.1')
        self.declare_parameter('image_frame', 'neo_camera_optical')
        self.declare_parameter('reconnect_delay', 2.0)

        origin = self.get_parameter('origin').value
        self.device_clock = DeviceTime(self.get_clock().now().nanoseconds)
        self.calibration = Device(origin).calibration_parameters()
        self.images = Samples(origin, 'gray_jpeg')
        self.next_connect_at = 0.0
        self.image_publisher = self.create_publisher(
            CompressedImage,
            '/neo/image/compressed',
            1,
        )
        self.camera_info_publisher = self.create_publisher(
            CameraInfo,
            '/neo/camera_info',
            1,
        )
        self.raw_image_publisher = self.create_publisher(
            Image,
            '/neo/image/raw',
            1,
        )
        self.header_publisher = self.create_publisher(
            String,
            '/neo/image/source_header',
            1,
        )
        self.timer = self.create_timer(0.01, self.publish_latest)

    def publish_latest(self):
        if self.images is None:
            if monotonic() < self.next_connect_at:
                return
            self.images = Samples(
                self.get_parameter('origin').value,
                'gray_jpeg',
            )

        try:
            image = self.images.latest()
        except (BufferError, ConnectionError, RuntimeError, ValueError) as error:
            delay = float(self.get_parameter('reconnect_delay').value)
            self.get_logger().warning(
                f'Neo image stream unavailable: {error}; retrying in {delay:g}s'
            )
            self.images.close()
            self.images = None
            self.next_connect_at = monotonic() + delay
            return

        if image is None or image['header']['stamp'] is None:
            return

        sec, nanosec = self.device_clock.split(image)
        stamp = Time(sec=sec, nanosec=nanosec)
        frame = self.get_parameter('image_frame').value
        compressed_image = convert_image(
            image, CompressedImage(), stamp, frame
        )
        camera_info = convert_camera_info(
            self.calibration,
            CameraInfo(),
            stamp,
            frame,
            image['config'],
        )
        pixels = cv2.imdecode(
            np.frombuffer(image['data'], dtype=np.uint8),
            cv2.IMREAD_GRAYSCALE,
        )
        if pixels is None:
            raise ValueError('Neo JPEG frame could not be decoded')

        expected_shape = (
            image['config']['height'],
            image['config']['width'],
        )
        if pixels.shape != expected_shape:
            raise ValueError(
                f'Neo image shape mismatch: expected {expected_shape}, '
                f'got {pixels.shape}'
            )

        raw_image = Image(
            header=compressed_image.header,
            height=pixels.shape[0],
            width=pixels.shape[1],
            encoding='mono8',
            is_bigendian=False,
            step=pixels.shape[1],
            data=pixels.tobytes(),
        )
        try:
            self.image_publisher.publish(compressed_image)
            self.raw_image_publisher.publish(raw_image)
            self.camera_info_publisher.publish(camera_info)
            self.header_publisher.publish(String(data=source_header(image)))
        except RCLError:
            if rclpy.ok():
                raise

    def close(self):
        if self.images is not None:
            self.images.close()


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = NeoImage()
        rclpy.spin(node)
    finally:
        if node is not None:
            node.close()
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
