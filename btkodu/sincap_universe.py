import rclpy
from rclpy.node import Node
from autoware_control_msgs.msg import Control 
import socket
import time
import threading

class SincapBridge(Node):
    def __init__(self):
        super().__init__('sincap_bridge')
        
        # --- AYARLAR ---
        self.ESP_IP = "192.168.1.126"
        self.PORT = 12345
        self.sock = None
        self.connected = False
        
        # --- DURUM TAKİBİ (Gereksiz veri gönderimini engellemek için) ---
        self.last_steer = -1
        self.last_speed = -1
        self.last_send_time = 0.0
        self.heartbeat_interval = 0.5  # Saniyede bir bağlantıyı canlı tutmak için zorunlu gönderim
        
        self.subscription = self.create_subscription(
            Control,
            '/control/command/control_cmd',
            self.cmd_callback,
            10)
            
        self.get_logger().info("Sincap Köprüsü Başlatılıyor (Universe)...")
        
        # Bağlantıyı arka planda başlat (ROS node'unu kilitlememek için)
        threading.Thread(target=self.connection_loop, daemon=True).start()

    def connection_loop(self):
        """ Arka planda sürekli bağlantıyı kontrol eden ve GELEN VERİYİ OKUYAN döngü """
        while rclpy.ok():
            if not self.connected:
                try:
                    self.get_logger().info(f"Sincap'a bağlanılıyor... ({self.ESP_IP}:{self.PORT})")
                    self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                    self.sock.settimeout(1.0) # Timeout süresini 1 saniyeye çektik
                    self.sock.connect((self.ESP_IP, self.PORT))
                    
                    # GECİKME ÖNLEYİCİ: Paketlerin birikmesini bekletmeden anında yolla (Nagle İptali)
                    self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    
                    self.connected = True
                    self.get_logger().info("BAĞLANTI BAŞARILI! Anlık iletişim devrede. 🚀")
                except Exception:
                    self.connected = False
                    time.sleep(2)
            else:
                # --- YENİ EKLENEN KISIM: BUFFER'I BOŞALTMAK İÇİN GELEN VERİYİ OKU ---
                try:
                    # ESP'den gelen FB verilerini oku ki bağlantı şişmesin
                    data = self.sock.recv(1024)
                    
                    if not data:
                        # Eğer data boş gelirse ESP bağlantıyı koparmış demektir
                        self.get_logger().warning("ESP bağlantısı kapandı!")
                        self.connected = False
                        if self.sock:
                            self.sock.close()
                    else:
                        # Gelen veriyi çöz (İstersen ekrana yazdırıp kontrol edebilirsin)
                        raw_data = data.decode('utf-8', errors='ignore').strip()
                        
                        # Terminalde çok kalabalık yapmasın diye şimdilik yorum satırında:
                        # self.get_logger().info(f"Gelen FB: {raw_data}")
                        
                except socket.timeout:
                    # Timeout normaldir, o an veri gelmemiş olabilir, döngüye devam et
                    pass
                except Exception as e:
                    self.get_logger().error(f"Bağlantı koptu (Okuma Hatası): {e}")
                    self.connected = False
                    if self.sock:
                        self.sock.close()

    def cmd_callback(self, msg):
        if not self.connected or not self.sock:
            return

        try:
            # --- 1. DİREKSİYON HESAPLAMA (0: Tam Sol, 100: Orta, 200: Tam Sağ) ---
            angle = msg.lateral.steering_tire_angle
            steer_cmd = int(100 + (angle * 170)) 
            steer_cmd = max(30, min(170, steer_cmd))

            # --- 2. HIZ HESAPLAMA ---
            speed = msg.longitudinal.velocity
            if speed > 0.05:  # İLERİ (750- 750)
                speed_cmd = 750 + int(speed * 40)
                speed_cmd = max(750, min(700, speed_cmd))
            elif speed < -0.05: # GERİ (850 - 950)
                speed_cmd = 850 + int(abs(speed) * 40)
                speed_cmd = max(850, min(950, speed_cmd))
            else: # DUR (500)
                speed_cmd = 500

            # --- 3. AKILLI GÖNDERİM MANTIĞI (Filtreleme) ---
            current_time = time.time()
            send_steer = (steer_cmd != self.last_steer)
            send_speed = (speed_cmd != self.last_speed)
            
            force_update = (current_time - self.last_send_time) > self.heartbeat_interval

            payload = ""
            if send_steer or force_update:
                payload += f"SN{steer_cmd}\n"
                self.last_steer = steer_cmd
                
            if send_speed or force_update:
                payload += f"SN{speed_cmd}\n"
                self.last_speed = speed_cmd

            if payload:
                self.sock.sendall(payload.encode())
                self.last_send_time = current_time

        except (socket.error, BrokenPipeError):
            self.get_logger().error("ESP bağlantısı koptu! Yeniden bağlanılacak...")
            self.connected = False
            if self.sock:
                self.sock.close()
        except Exception as e:
            self.get_logger().error(f"Beklenmeyen hata: {e}")

def main(args=None):
    rclpy.init(args=args)
    node = SincapBridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()
