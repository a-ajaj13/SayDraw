from setuptools import find_packages, setup

package_name = 'saydraw_control'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='ajaj-16',
    maintainer_email='181644207+a-ajaj13@users.noreply.github.com',
    description='TODO: Package description',
    license='TODO: License declaration',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'saydraw_bridge = saydraw_control.saydraw_bridge:main',
            'saydraw_controller = saydraw_control.saydraw_control_action_server:main',
            'saydraw_robot = saydraw_control.saydraw_robot_server:main',
        ],
    },
)
