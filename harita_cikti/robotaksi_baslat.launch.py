import os
from launch import LaunchDescription
from launch_ros.actions import Node

def generate_launch_description():
    
    # --- AYARLAR ---
    map_file = os.path.expanduser('~/harita_cikti/yarisma_haritasi.yaml')
    lidar_topic = '/rslidar_points'
    lidar_frame = 'lidar_link'
    base_frame = 'base_link'
    odom_frame = 'odom'
    # ----------------

    return LaunchDescription([
        
        # 1. BAGLANTI 1: Robot Govdesi -> Lidar (Sabit)
        Node(
            package='tf2_ros',
            executable='static_transform_publisher',
            name='base_to_lidar',
            arguments=['0', '0', '0', '0', '0', '0', base_frame, lidar_frame]
        ),

        # 2. BAGLANTI 2: Odometri -> Robot Govdesi (GECICI/SAHTE)
        # Robotun tekerlek verisi gelmedigi icin "Robot hic kipirdamiyor" diyoruz.
        # Robot hareket etmeyecek ama haritada yerini bulabilecek.
        Node(
            package='tf2_ros',
            executable='static_transform_publisher',
            name='odom_to_base',
            arguments=['0', '0', '0', '0', '0', '0', odom_frame, base_frame]
        ),

        # 3. 3D LIDAR -> 2D LASER SCAN DONUSTURUCU
        Node(
            package='pointcloud_to_laserscan',
            executable='pointcloud_to_laserscan_node',
            name='pointcloud_to_laserscan',
            output='screen',
            parameters=[{
                'target_frame': base_frame,
                'transform_tolerance': 0.01,
                'min_height': -0.5,
                'max_height': 1.0,
                'angle_min': -3.1415,
                'angle_max': 3.1415,
                'angle_increment': 0.0087,
                'scan_time': 0.1,
                'range_min': 0.3,
                'range_max': 100.0,
                'use_inf': True
            }],
            remappings=[
                ('cloud_in', lidar_topic),
                ('scan', '/scan')
            ]
        ),

        # 4. HARITA SUNUCUSU
        Node(
            package='nav2_map_server',
            executable='map_server',
            name='map_server',
            output='screen',
            parameters=[{'yaml_filename': map_file}]
        ),

        # 5. AMCL (Konum Bulucu)
        Node(
            package='nav2_amcl',
            executable='amcl',
            name='amcl',
            output='screen',
            parameters=[{
                'use_sim_time': False,
                'base_frame_id': base_frame,
                'global_frame_id': 'map',
                'odom_frame_id': odom_frame,
                'scan_topic': '/scan',
                'min_particles': 500,
                'max_particles': 3000,
                'initial_pose_x': 0.0, # Baslangic tahmini
                'initial_pose_y': 0.0,
                'initial_pose_a': 0.0
            }]
        ),

        # 6. YONETICI (Lifecycle Manager)
        Node(
            package='nav2_lifecycle_manager',
            executable='lifecycle_manager',
            name='lifecycle_manager_localization',
            output='screen',
            parameters=[{'use_sim_time': False},
                        {'autostart': True},
                        {'node_names': ['map_server', 'amcl']}]
        )
    ])
