import os
from launch import LaunchDescription
from launch_ros.actions import Node
from ament_index_python.packages import get_package_share_directory

def generate_launch_description():
    
    # Harita dosyanin TAM yolu (Eger farkliysa burayi duzelt)
    map_file = os.path.expanduser('~/harita_cikti/yarisma_haritasi.yaml')

    # Lifecycle Manager'in yonetecegi nodlar
    lifecycle_nodes = ['map_server']

    return LaunchDescription([
        # 1. Harita Sunucusu (Map Server)
        Node(
            package='nav2_map_server',
            executable='map_server',
            name='map_server',
            output='screen',
            parameters=[{'yaml_filename': map_file}]
        ),

        # 2. Yasam Dongusu Yoneticisi (Lifecycle Manager)
        # Bu olmazsa harita sunucusu "bekleme modunda" kalir ve harita gorunmez
        Node(
            package='nav2_lifecycle_manager',
            executable='lifecycle_manager',
            name='lifecycle_manager_map',
            output='screen',
            parameters=[{'use_sim_time': False},
                        {'autostart': True},
                        {'node_names': lifecycle_nodes}]
        )
    ])
