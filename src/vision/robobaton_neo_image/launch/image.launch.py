from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            'origin',
            default_value='http://192.168.11.1',
        ),
        DeclareLaunchArgument(
            'image_frame',
            default_value='neo_camera_optical',
        ),
        Node(
            package='robobaton_neo_image',
            executable='neo_image',
            name='neo_image',
            output='screen',
            parameters=[{
                'origin': LaunchConfiguration('origin'),
                'image_frame': LaunchConfiguration('image_frame'),
            }],
        ),
    ])
