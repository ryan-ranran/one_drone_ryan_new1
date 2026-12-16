from pathlib import Path

import yaml

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def launch_camera(context, *args, **kwargs):
    calibration_file = Path(
        LaunchConfiguration('calibration_file').perform(context)
    ).expanduser()
    calibration_text = calibration_file.read_text()
    cameras = yaml.safe_load('\n'.join(
        line for line in calibration_text.splitlines()
        if not line.startswith('%YAML')
    ))
    for camera in ('cam0', 'cam1'):
        values = cameras.get(camera)
        if (
            not isinstance(values, dict)
            or values.get('camera_model') != 'pinhole'
            or values.get('distortion_model') != 'radtan'
        ):
            raise ValueError(
                f'{camera} must use pinhole/radtan calibration'
            )

    expected_width = int(LaunchConfiguration('width').perform(context)) // 2
    expected_height = int(LaunchConfiguration('height').perform(context))
    cam0 = cameras['cam0']
    cam1 = cameras['cam1']
    for name, camera in (('cam0', cam0), ('cam1', cam1)):
        if camera.get('resolution') != [expected_width, expected_height]:
            raise ValueError(
                f'{name} calibration resolution does not match the split image: '
                f'{expected_width}x{expected_height}'
            )
        if (
            len(camera.get('intrinsics', [])) != 4
            or len(camera.get('distortion_coeffs', [])) != 4
        ):
            raise ValueError(
                f'{name} calibration requires four intrinsics and four '
                'distortion coefficients'
            )

    return [Node(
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
            'left_intrinsics': cam0['intrinsics'],
            'left_distortion': cam0['distortion_coeffs'],
            'right_intrinsics': cam1['intrinsics'],
            'right_distortion': cam1['distortion_coeffs'],
        }],
    )]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            'device',
            default_value=(
                '/dev/v4l/by-id/'
                'usb-USB_Camera_USB_Camera_01.00.00-video-index0')),
        DeclareLaunchArgument('width', default_value='1280'),
        DeclareLaunchArgument('height', default_value='480'),
        DeclareLaunchArgument('fps', default_value='25'),
        DeclareLaunchArgument('publish_bgr8', default_value='false'),
        DeclareLaunchArgument('publish_mjpeg', default_value='false'),
        DeclareLaunchArgument(
            'calibration_file',
            default_value=(
                '/workspace/one_drone/deploy/calibration/'
                'ov9782_retry3/kalibr_imucam_chain.yaml'
            ),
        ),
        OpaqueFunction(function=launch_camera),
    ])
