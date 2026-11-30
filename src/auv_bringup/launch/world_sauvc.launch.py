"""Generate one seeded SAUVC layout, run Gazebo Harmonic, and spawn ORCA_V3.

Randomizes flare positions (and the blue bucket slot) per launch, unless a fixed
seed is given. Spawns the ORCA_V3 robot inside the pool; the spawn point follows
the selected mode (final = starting zone, quali = lane 1/2/3) and can be
overridden with spawn_x/spawn_y/spawn_z/spawn_yaw. Bridges its pose/imu/camera
topics.
"""
import os
from pathlib import Path
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile

from ament_index_python.packages import get_package_share_directory, get_package_prefix
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, IncludeLaunchDescription,
    LogInfo, OpaqueFunction, RegisterEventHandler, SetEnvironmentVariable)
from launch.event_handlers import OnShutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import Command, LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def setup(context):
    pkg = Path(get_package_share_directory('auv_bringup'))
    mode = LaunchConfiguration('mode').perform(context)
    lane = int(LaunchConfiguration('qual_lane').perform(context))
    if mode not in ('quali', 'final') or lane not in (1, 2, 3):
        raise ValueError('mode harus quali/final; qual_lane harus 1/2/3')

    # Spawn default per mode (di dalam kolam):
    #   final : starting zone (32,-11), menghadap +Y (yaw=pi/2), sedikit terendam
    #   quali : x=4 (jauh dari dinding ujung), lane y=-10/0/10, menghadap +X
    if mode == 'quali':
        defaults = [4.0, (-10., 0., 10.)[lane - 1], -0.6, 0.0]
    else:
        defaults = [32.0, -11.0, -0.3, 1.5707963]
    spawn = []
    for name, default in zip(('spawn_x', 'spawn_y', 'spawn_z', 'spawn_yaw'), defaults):
        value = LaunchConfiguration(name).perform(context)
        spawn.append(float(value) if value else default)

    # Clamp pengaman agar override tidak pernah masuk dinding/lantai.
    # Kolam: x 0..50, y +-12.5, lantai dangkal -1.28, permukaan 0.
    spawn[0] = min(max(spawn[0], 2.0), 48.0)
    spawn[1] = min(max(spawn[1], -11.5), 11.5)
    spawn[2] = min(max(spawn[2], -1.0), -0.2)

    text_seed = LaunchConfiguration('seed').perform(context)
    seed = secrets.randbits(31) if text_seed == 'random' else int(text_seed)

    temp = Path(tempfile.mkdtemp(prefix='orca_sauvc_v6_'))
    world = temp / 'world_sauvc.sdf'
    try:
        generated = subprocess.run([
            sys.executable, str(pkg / 'scripts/generate_sauvc.py'),
            '--config', str(pkg / 'config/sauvc_pool.json'),
            '--template', str(pkg / 'worlds/world_sauvc.sdf'),
            '--output', str(world), '--seed', str(seed),
        ], check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as exc:
        shutil.rmtree(temp, ignore_errors=True)
        raise RuntimeError('SAUVC layout generation failed: ' + exc.stderr) from exc
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise

    def cleanup(_context):
        shutil.rmtree(temp, ignore_errors=True)
        return []

    plugin_lib = str(Path(get_package_prefix('auv_bringup')) / 'lib')
    auv_desc = Path(get_package_share_directory('auv_description'))
    urdf_path = str(auv_desc / 'urdf' / 'auv.urdf.xacro')
    rviz_path = str(auv_desc / 'rviz' / 'urdf_config.rviz')
    robot_description = ParameterValue(Command(['xacro ', urdf_path]), value_type=str)
    return [
        LogInfo(msg='ORCA SAUVC V6: ' + generated.stdout.strip()),
        LogInfo(msg=f'seed={seed}; layout={world.with_suffix(".layout.json")}'),
        LogInfo(msg=f'mode={mode}; spawn=({spawn[0]}, {spawn[1]}, {spawn[2]}, yaw={spawn[3]})'),
        RegisterEventHandler(OnShutdown(on_shutdown=[OpaqueFunction(function=cleanup)])),
        SetEnvironmentVariable('GZ_SIM_SYSTEM_PLUGIN_PATH',
            plugin_lib + ':' + os.environ.get('GZ_SIM_SYSTEM_PLUGIN_PATH', '')),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                str(Path(get_package_share_directory('ros_gz_sim')) / 'launch/gz_sim.launch.py')),
            launch_arguments={'gz_version': '8', 'gz_args': '-r ' + shlex.quote(str(world))}.items()),
        Node(package='robot_state_publisher', executable='robot_state_publisher',
             parameters=[{'robot_description': robot_description}]),
        Node(package='ros_gz_sim', executable='create',
             arguments=['-topic', 'robot_description',
                        '-x', str(spawn[0]), '-y', str(spawn[1]),
                        '-z', str(spawn[2]), '-Y', str(spawn[3])]),
        Node(package='ros_gz_bridge', executable='parameter_bridge',
             arguments=['/model/ORCA_V3/pose@geometry_msgs/msg/Pose[gz.msgs.Pose']),
        Node(package='ros_gz_bridge', executable='parameter_bridge',
             arguments=['/world/empty/model/ORCA_V3/link/base_footprint/sensor/imu_sensor/imu@sensor_msgs/msg/Imu[gz.msgs.IMU']),
        Node(package='ros_gz_bridge', executable='parameter_bridge',
             arguments=['/camera/image_raw@sensor_msgs/msg/Image@gz.msgs.Image']),
        Node(package='ros_gz_bridge', executable='parameter_bridge',
             arguments=['/camera/camera_info@sensor_msgs/msg/CameraInfo@gz.msgs.CameraInfo']),
        Node(package='rviz2', executable='rviz2', output='screen', arguments=['-d', rviz_path]),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('seed', default_value='random'),
        DeclareLaunchArgument('mode', default_value='final'),
        DeclareLaunchArgument('qual_lane', default_value='1'),
        *[DeclareLaunchArgument(name, default_value='')
          for name in ('spawn_x', 'spawn_y', 'spawn_z', 'spawn_yaw')],
        OpaqueFunction(function=setup),
    ])
