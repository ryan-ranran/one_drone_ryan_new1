from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            'device',
            default_value=(
                '/dev/v4l/by-id/'
                'usb-USB_Camera_USB_Camera_01.00.00-video-index0')),
        DeclareLaunchArgument('width', default_value='1280'),
        DeclareLaunchArgument('height', default_value='480'),
        DeclareLaunchArgument('fps', default_value='120'),
        DeclareLaunchArgument('publish_bgr8', default_value='false'),
        DeclareLaunchArgument('publish_mjpeg', default_value='false'),
        Node(
            package='camera_test',
            executable='v4l2_stereo',
            name='v4l2_stereo',
            output='screen',
            parameters=[{
                'device': LaunchConfiguration('device'),
                'width': LaunchConfiguration('width'),
                'height': LaunchConfiguration('height'),
                'fps': LaunchConfiguration('fps'),
                'publish_bgr8': LaunchConfiguration('publish_bgr8'),
                'publish_mjpeg': LaunchConfiguration('publish_mjpeg'),
            }],
        ),
    ])
