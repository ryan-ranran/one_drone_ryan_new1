#!/usr/bin/env python3
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image


DEFAULT_OUTPUT = Path(__file__).resolve().parent / "test"


def stamp_key(message):
    return (
        message.header.stamp.sec,
        message.header.stamp.nanosec,
    )


def image_to_bgr(message):
    channels = {
        "mono8": 1,
        "bgr8": 3,
        "rgb8": 3,
    }.get(message.encoding)
    if channels is None:
        raise ValueError(f"不支持的图像编码: {message.encoding}")

    row_bytes = message.width * channels
    if message.step < row_bytes:
        raise ValueError(f"图像 step 无效: {message.step} < {row_bytes}")

    raw = np.frombuffer(message.data, dtype=np.uint8)
    expected_size = message.height * message.step
    if raw.size < expected_size:
        raise ValueError(f"图像数据不足: {raw.size} < {expected_size}")

    rows = raw[:expected_size].reshape(message.height, message.step)
    image = rows[:, :row_bytes].reshape(message.height, message.width, channels)
    if message.encoding == "mono8":
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if message.encoding == "rgb8":
        return cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    return image


class StereoCapture(Node):
    def __init__(self, args):
        super().__init__("capture_stereo")
        self.args = args
        self.output = Path(args.output).expanduser().resolve()
        self.output.mkdir(parents=True, exist_ok=True)
        self.latest = {"left": {}, "right": {}}
        self.saved = 0

        qos = QoSProfile(
            reliability=ReliabilityPolicy.BEST_EFFORT,
            history=HistoryPolicy.KEEP_LAST,
            depth=1,
        )
        self.left_sub = self.create_subscription(
            Image, args.left_topic, self.on_left, qos)
        self.right_sub = self.create_subscription(
            Image, args.right_topic, self.on_right, qos)

        self.get_logger().info(
            f"等待同步双目图像；左目={args.left_topic}，"
            f"右目={args.right_topic}，输出目录={self.output}")

    def on_left(self, message):
        self.receive("left", message)

    def on_right(self, message):
        self.receive("right", message)

    def receive(self, side, message):
        key = stamp_key(message)
        self.latest[side][key] = message
        other = "right" if side == "left" else "left"
        if key not in self.latest[other]:
            self.trim_messages()
            return

        left_message = self.latest["left"].pop(key)
        right_message = self.latest["right"].pop(key)
        self.save_pair(left_message, right_message)

    def trim_messages(self):
        maximum = max(2, self.args.queue_size)
        for pending in self.latest.values():
            if len(pending) > maximum:
                for key in sorted(pending)[:-maximum]:
                    del pending[key]

    def save_pair(self, left_message, right_message):
        left = image_to_bgr(left_message)
        right = image_to_bgr(right_message)
        if left.shape != right.shape:
            self.get_logger().error(
                f"左右图尺寸不同: {left.shape} 和 {right.shape}")
            return

        self.saved += 1
        stamp = stamp_key(left_message)
        stem = f"{stamp[0]}_{stamp[1]:09d}"
        left_path = self.output / f"{stem}_left.jpg"
        right_path = self.output / f"{stem}_right.jpg"
        combined_path = self.output / f"{stem}_stereo.jpg"

        if not cv2.imwrite(str(left_path), left):
            raise RuntimeError(f"保存失败: {left_path}")
        if not cv2.imwrite(str(right_path), right):
            raise RuntimeError(f"保存失败: {right_path}")
        cv2.imwrite(str(combined_path), np.hstack((left, right)))

        left_gray = cv2.cvtColor(left, cv2.COLOR_BGR2GRAY)
        right_gray = cv2.cvtColor(right, cv2.COLOR_BGR2GRAY)
        self.get_logger().info(
            f"[{self.saved}/{self.args.count}] "
            f"左目={left.shape[1]}x{left.shape[0]} "
            f"mean/std={left_gray.mean():.1f}/{left_gray.std():.1f}，"
            f"右目 mean/std={right_gray.mean():.1f}/{right_gray.std():.1f}")
        self.get_logger().info(
            f"已保存: {left_path.name}、{right_path.name}、"
            f"{combined_path.name}")

        if self.saved >= self.args.count:
            raise SystemExit(0)


def parse_args():
    parser = argparse.ArgumentParser(
        description="从 ROS 2 双目话题同步保存左右图和拼接图")
    parser.add_argument(
        "--left-topic",
        default="/camera/ov9782/left/image_raw",
        help="左目 Image 话题")
    parser.add_argument(
        "--right-topic",
        default="/camera/ov9782/right/image_raw",
        help="右目 Image 话题")
    parser.add_argument(
        "--count", type=int, default=1, help="需要保存的双目图片组数")
    parser.add_argument(
        "--output", default=str(DEFAULT_OUTPUT), help="图片输出目录")
    parser.add_argument(
        "--timeout", type=float, default=15.0, help="等待图像的超时秒数")
    parser.add_argument(
        "--queue-size", type=int, default=8, help="等待时间戳配对的队列大小")
    args = parser.parse_args()
    if args.count <= 0:
        parser.error("--count 必须大于 0")
    if args.timeout <= 0:
        parser.error("--timeout 必须大于 0")
    if args.queue_size <= 0:
        parser.error("--queue-size 必须大于 0")
    return args


def main():
    args = parse_args()
    rclpy.init(args=sys.argv)
    node = StereoCapture(args)
    exit_code = 0
    try:
        deadline = node.get_clock().now().nanoseconds + int(args.timeout * 1e9)
        while rclpy.ok() and node.saved < args.count:
            rclpy.spin_once(node, timeout_sec=0.1)
            if node.get_clock().now().nanoseconds >= deadline:
                node.get_logger().error(
                    f"等待图像超时 {args.timeout:.1f} 秒，"
                    f"已保存 {node.saved} 组")
                exit_code = 1
                break
    except SystemExit:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
