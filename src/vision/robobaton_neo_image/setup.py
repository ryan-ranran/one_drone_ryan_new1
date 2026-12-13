from setuptools import setup


package_name = 'robobaton_neo_image'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    package_dir={package_name: 'src'},
    data_files=[
        (
            'share/ament_index/resource_index/packages',
            ['resource/' + package_name],
        ),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', ['launch/image.launch.py']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='ECUST Origin Sentry Team',
    maintainer_email='team@example.com',
    description='ROS 2 image-only bridge for the RoboBaton Neo camera stream',
    license='Proprietary',
    entry_points={
        'console_scripts': [
            'neo_image = robobaton_neo_image.node:main',
        ],
    },
)
