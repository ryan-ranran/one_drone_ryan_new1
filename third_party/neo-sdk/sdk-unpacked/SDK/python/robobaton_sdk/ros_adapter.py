import json
import math
import queue
import threading

from .client import Device, validate_imu
from .calibration import validate as validate_calibration


class DeviceTime:
    """One ROS-node-start epoch plus device-relative time, with integer arithmetic."""
    def __init__(self, host_start_ns):
        if type(host_start_ns) is not int or host_start_ns <= 0:
            raise ValueError('Host ROS clock must be running when the node starts')
        self.host_start_ns = host_start_ns

    def split(self, sample):
        stamp = sample['header']['stamp']
        if stamp is None:
            return None
        if (not isinstance(stamp, dict) or type(stamp.get('sec')) is not int
                or type(stamp.get('nanosec')) is not int or stamp['sec'] < 0
                or not 0 <= stamp['nanosec'] < 10**9):
            raise ValueError('Invalid device-relative timestamp')
        sec, ns = divmod(self.host_start_ns + stamp['sec'] * 10**9 + stamp['nanosec'], 10**9)
        if sec > 2147483647:
            raise ValueError('Mapped timestamp exceeds ROS 2 time range')
        return sec, ns


class Samples:
    def __init__(self, origin, channel='odometry'):
        if channel not in ('odometry', 'gray_jpeg', 'imu'):
            raise ValueError('Choose odometry, gray_jpeg or imu')
        self.channel = channel
        self.items = queue.Queue(maxsize=1000 if channel == 'imu' else 1)
        self.error = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._read, args=(origin,), daemon=True)
        self.thread.start()

    def _put(self, value):
        if self.channel == 'imu':
            if isinstance(value, Exception):
                self.error = value
                return
            try:
                self.items.put_nowait(value)
            except queue.Full:
                raise BufferError('IMU queue overflow; start a new ROS session')
            return
        try:
            self.items.put_nowait(value)
        except queue.Full:
            try:
                self.items.get_nowait()
            except queue.Empty:
                pass
            self.items.put_nowait(value)

    def _read(self, origin):
        stream = None
        try:
            stream = Device(origin).observe([self.channel])
            previous_seq = None
            previous_ns = None
            for name, fmt, sequence, value in stream:
                if self.stop.is_set():
                    break
                if name != self.channel:
                    continue
                seq = int(value['header']['seq'])
                stamp = value['header']['stamp']
                if previous_seq is not None and seq <= previous_seq:
                    raise ValueError('Device sequence reset; start a new ROS session')
                if self.channel == 'imu' and previous_seq is not None and seq != previous_seq + 1:
                    raise ValueError('IMU sequence gap; start a new ROS session')
                previous_seq = seq
                if stamp is not None:
                    ns = stamp['sec'] * 10**9 + stamp['nanosec']
                    if previous_ns is not None and ns <= previous_ns:
                        raise ValueError('Device clock reset; start a new ROS session')
                    previous_ns = ns
                self._put(value)
            if not self.stop.is_set():
                raise ConnectionError('Device stream ended; start a new ROS session')
        except Exception as error:
            self._put(error)
        finally:
            if stream is not None:
                stream.close()

    def latest(self):
        if self.error is not None:
            raise self.error
        try:
            value = self.items.get_nowait()
        except queue.Empty:
            return None
        if isinstance(value, Exception):
            raise value
        return value

    def close(self):
        self.stop.set()
        self.thread.join(timeout=0.5)


def convert(sample, message, stamp, world_frame, imu_frame, pose_variance, twist_variance):
    if sample['pose'] is None or sample['twist'] is None or sample['header']['stamp'] is None:
        return None
    if not world_frame or not imu_frame or world_frame == imu_frame:
        raise ValueError('Use distinct nonempty world/IMU frame names')
    for value in (pose_variance, twist_variance):
        if not math.isfinite(value) or value <= 0:
            raise ValueError('Assumed variance must be finite and positive')
    message.header.stamp = stamp
    message.header.frame_id = world_frame
    message.child_frame_id = imu_frame
    for axis in ('x', 'y', 'z'):
        setattr(message.pose.pose.position, axis, sample['pose']['position'][axis])
        setattr(message.twist.twist.linear, axis, sample['twist']['linear'][axis])
        setattr(message.twist.twist.angular, axis, sample['twist']['angular'][axis])
    for axis in ('x', 'y', 'z', 'w'):
        setattr(message.pose.pose.orientation, axis, sample['pose']['orientation'][axis])
    message.pose.covariance = [pose_variance if index % 7 == 0 else 0.0 for index in range(36)]
    message.twist.covariance = [twist_variance if index % 7 == 0 else 0.0 for index in range(36)]
    return message


def source_header(sample):
    return json.dumps(sample['header'], separators=(',', ':'))


def convert_image(sample, message, stamp, frame):
    if not frame:
        raise ValueError('Use a nonempty image optical frame')
    message.header.stamp = stamp
    message.header.frame_id = frame
    message.format = 'mono8; jpeg compressed mono8'
    message.data = sample['data']
    return message


def convert_imu(sample, message, stamp, frame):
    validate_imu(sample)
    if not frame:
        raise ValueError('Use a nonempty IMU frame')
    message.header.stamp = stamp
    message.header.frame_id = frame
    for name in ('linear_acceleration', 'angular_velocity'):
        for axis in ('x', 'y', 'z'):
            setattr(getattr(message, name), axis, float(sample[name][axis]))
    message.orientation_covariance = [-1.0] + [0.0] * 8
    message.angular_velocity_covariance = [0.0] * 9
    message.linear_acceleration_covariance = [0.0] * 9
    return message


def convert_camera_info(calibration, message, stamp, frame, config):
    validate_calibration(calibration)
    camera = calibration['camera']
    if not frame or (config['width'], config['height']) != (camera['width'], camera['height']):
        raise ValueError('CameraInfo frame or image resolution mismatch')
    message.header.stamp = stamp
    message.header.frame_id = frame
    message.width, message.height = camera['width'], camera['height']
    # DS is not plumb_bob or equidistant. No rectified projection is claimed.
    message.distortion_model = 'double_sphere'
    k = camera['intrinsics']
    intrinsic = [float(k['fx']), 0.0, float(k['cx']), 0.0, float(k['fy']), float(k['cy']), 0.0, 0.0, 1.0]
    if calibration.get('source') != 'saved':
        intrinsic = [0.0] * 9  # ROS uncalibrated convention; nominal values remain in JSON.
    for name, value in (('d', [float(k['xi']), float(k['alpha'])]),
                        ('k', intrinsic), ('r', [1.0,0.0,0.0,0.0,1.0,0.0,0.0,0.0,1.0]),
                        ('p', [0.0] * 12)):
        setattr(message, name if hasattr(message, name) else name.upper(), value)
    return message
