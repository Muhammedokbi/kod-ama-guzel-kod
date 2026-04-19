import rclpy
from rclpy.node import Node
from sensor_msgs.msg import PointCloud2
import sensor_msgs_py.point_cloud2 as pc2

class HaritaKaydedici(Node):
    def __init__(self):
        super().__init__('harita_kaydedici')
        # Harita konusunu dinle
        self.subscription = self.create_subscription(
            PointCloud2,
            '/kiss/local_map',
            self.listener_callback,
            10)
        self.sayac = 0
        self.get_logger().info('Harita verisi bekleniyor... (Bag dosyasini oynatin)')

    def listener_callback(self, msg):
        self.get_logger().info(f'Veri yakalandi! Nokta sayisi: {msg.width * msg.height}')
        
        # Dosya ismini belirle
        dosya_adi = f"benim_haritam_{self.sayac}.pcd"
        
        # Veriyi oku
        points = pc2.read_points_list(msg, field_names=("x", "y", "z"), skip_nans=True)
        
        # PCD dosyasi olarak yaz (ASCII formati)
        with open(dosya_adi, 'w') as f:
            f.write("# .PCD v0.7 - Point Cloud Data file format\n")
            f.write("VERSION 0.7\n")
            f.write("FIELDS x y z\n")
            f.write("SIZE 4 4 4\n")
            f.write("TYPE F F F\n")
            f.write("COUNT 1 1 1\n")
            f.write(f"WIDTH {len(points)}\n")
            f.write("HEIGHT 1\n")
            f.write("VIEWPOINT 0 0 0 1 0 0 0\n")
            f.write(f"POINTS {len(points)}\n")
            f.write("DATA ascii\n")
            for p in points:
                f.write(f"{p.x} {p.y} {p.z}\n")
        
        self.get_logger().info(f'BASARILI: {dosya_adi} kaydedildi.')
        self.sayac += 1

def main(args=None):
    rclpy.init(args=args)
    node = HaritaKaydedici()
    rclpy.spin(node)
    rclpy.shutdown()

if __name__ == '__main__':
    main()
