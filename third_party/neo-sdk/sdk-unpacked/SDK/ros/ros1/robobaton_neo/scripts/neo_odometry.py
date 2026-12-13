#!/usr/bin/env python3
import rospy
import json
from nav_msgs.msg import Odometry
from std_msgs.msg import String
from sensor_msgs.msg import CompressedImage, Imu, CameraInfo
from robobaton_sdk import Device
from robobaton_sdk.ros_adapter import Samples, convert, convert_image, source_header, convert_imu, convert_camera_info, DeviceTime


def main():
    rospy.init_node('neo_odometry')
    clock = DeviceTime(rospy.Time.now().to_nsec())
    calibration = Device(rospy.get_param('~origin', 'http://192.168.11.1')).calibration_parameters()
    rospy.logwarn('CameraInfo uses custom double_sphere D=[xi,alpha]; no rectified P. Time = node-start host time + device-relative time; no external-clock synchronization.')
    calibration_publisher = rospy.Publisher('/neo/calibration', String, queue_size=1, latch=True)
    calibration_publisher.publish(String(data=json.dumps(calibration)))
    camera_publisher = rospy.Publisher('/neo/camera_info', CameraInfo, queue_size=1)
    imu_publisher = rospy.Publisher('/neo/imu', Imu, queue_size=1000)
    imu_headers = rospy.Publisher('/neo/imu/source_header', String, queue_size=1000)
    imu_samples = Samples(rospy.get_param('~origin', 'http://192.168.11.1'), 'imu')
    samples = Samples(rospy.get_param('~origin', 'http://192.168.11.1'))
    images = Samples(rospy.get_param('~origin', 'http://192.168.11.1'), 'gray_jpeg')
    image_frame = rospy.get_param('~image_frame', 'neo_camera_optical')
    image_publisher = rospy.Publisher('/neo/image/compressed', CompressedImage, queue_size=1)
    image_headers = rospy.Publisher('/neo/image/source_header', String, queue_size=1)
    world = rospy.get_param('~world_frame', 'neo_world')
    imu = rospy.get_param('~imu_frame', 'neo_imu')
    pose_variance = float(rospy.get_param('~assumed_pose_variance', 1000000.0))
    twist_variance = float(rospy.get_param('~assumed_twist_variance', 1000000.0))
    publisher = rospy.Publisher('/neo/odometry', Odometry, queue_size=1)
    headers = rospy.Publisher('/neo/source_header', String, queue_size=1)
    rate = rospy.Rate(100)
    try:
        while not rospy.is_shutdown():
            image = images.latest()
            if image is not None and image['header']['stamp'] is not None:
                stamp = rospy.Time(*clock.split(image))
                info = convert_camera_info(calibration, CameraInfo(), stamp, image_frame, image['config'])
                image_publisher.publish(convert_image(image, CompressedImage(), stamp, image_frame))
                camera_publisher.publish(info)
                image_headers.publish(String(data=source_header(image)))
            for _ in range(1000):
                sample = imu_samples.latest()
                if sample is None:
                    break
                imu_publisher.publish(convert_imu(sample, Imu(), rospy.Time(*clock.split(sample)), imu))
                imu_headers.publish(String(data=source_header(sample)))
            sample = samples.latest()
            if sample is not None and sample['header']['stamp'] is not None:
                message = convert(sample, Odometry(), rospy.Time(*clock.split(sample)), world, imu, pose_variance, twist_variance)
                if message is not None:
                    publisher.publish(message)
                    headers.publish(String(data=source_header(sample)))
            rate.sleep()
    finally:
        samples.close()
        images.close()
        imu_samples.close()


if __name__ == '__main__':
    try:
        main()
    except rospy.ROSInterruptException:
        pass
