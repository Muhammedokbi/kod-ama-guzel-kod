import socket
import csv
import math
import time
import random
import cv2
import numpy as np
from pymavlink import mavutil

def haversine(lat1, lon1, lat2, lon2):
    R = 6371000
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi/2)**2 + math.cos(phi1)*math.cos(phi2)*math.sin(d_lambda/2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))
    return R * c

def read_waypoints(csv_path):
    waypoints = []
    with open(csv_path, newline='') as csvfile:
        reader = csv.reader(csvfile)
        next(reader)
        for row in reader:
            if len(row) >= 3:
                lat, lon, heading = float(row[0]), float(row[1]), float(row[2])
                waypoints.append((lat, lon, heading))
    return waypoints

def calculate_steering_smooth(current_lat, current_lon, current_heading, target_lat, target_lon, idx):
    y = math.sin(math.radians(target_lon - current_lon)) * math.cos(math.radians(target_lat))
    x = math.cos(math.radians(current_lat)) * math.sin(math.radians(target_lat)) - \
        math.sin(math.radians(current_lat)) * math.cos(math.radians(target_lat)) * math.cos(math.radians(target_lon - current_lon))
    target_bearing = (math.degrees(math.atan2(y, x)) + 360) % 360

    diff = target_bearing - current_heading
    if diff > 180:
        diff -= 360
    if diff < -180:
        diff += 360

    max_angle = 54
    if idx < 5:
        max_angle = 24

    angle_ratio = max(-1, min(1, diff / max_angle))
    steering_val = int(100 + angle_ratio * 100)
    
    # Grafiksel ekranda basabilmek için diff ve target_bearing'i de döndürüyoruz
    return max(0, min(200, steering_val)), diff, target_bearing

def send_steering(sock, steering):
    if abs(steering - 100) < 2:
        steering += random.choice([-1, 0, 1])
        steering = max(0, min(200, steering))
    cmd_steering = f"SN{steering}\n"
    sock.send(cmd_steering.encode())
    time.sleep(0.05)

def send_speed(sock, speed):
    cmd_speed = f"SN{speed}\n"
    sock.send(cmd_speed.encode())
    time.sleep(0.05)

def latlon_to_xy(lat, lon, lat_min, lat_max, lon_min, lon_max, img_w, img_h):
    # Sıfıra bölme hatasını önlemek için küçük bir kontrol
    if lon_max == lon_min: lon_max += 0.00001
    if lat_max == lat_min: lat_max += 0.00001
    
    x = int((lon - lon_min) / (lon_max - lon_min) * img_w)
    y = int((lat_max - lat) / (lat_max - lat_min) * img_h)
    return x, y

def main():
    TCP_IP = "192.168.1.213"
    TCP_PORT = 12345
    MAV_PORT = "/dev/ttyACM0"

    waypoints = read_waypoints("canli_log.csv")
    if not waypoints:
        print("[ERROR] Waypoints boş veya bulunamadı.")
        return

    lats = [wp[0] for wp in waypoints]
    lons = [wp[1] for wp in waypoints]
    lat_min, lat_max = min(lats), max(lats)
    lon_min, lon_max = min(lons), max(lons)

    # Ekran boyutlarını ayarlıyoruz (Sol 800 harita, Sağ 400 panel)
    map_w, map_h = 800, 600
    panel_w = 400
    img_w = map_w + panel_w
    img_h = map_h

    # Harita altlığını oluştur
    base_map = np.zeros((map_h, map_w, 3), dtype=np.uint8)
    base_map[:] = (30, 30, 30)

    for lat, lon, _ in waypoints:
        x, y = latlon_to_xy(lat, lon, lat_min, lat_max, lon_min, lon_max, map_w, map_h)
        cv2.circle(base_map, (x, y), 3, (0, 255, 255), -1)
    mav = mavutil.mavlink_connection(MAV_PORT, baud=57600)
    print("[INFO] MAVLink bağlantısı kuruldu. Heartbeat (Kalp atışı) bekleniyor...")
    
    # Sistemin tam oturması için ilk sinyali bekle
    mav.wait_heartbeat()
    print("[INFO] Heartbeat alındı, sistem hazır!")

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect((TCP_IP, TCP_PORT))
    print("[INFO] TCP bağlantısı kuruldu.")

    speed_forward = 750
    send_speed(sock, speed_forward)

    idx = 0
    lookahead = 5

    window_name = "Otonom_Arac_Dashboard"
    cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)

    try:
        while idx < len(waypoints):
            try:
                # Pymavlink'in içsel hatalarını yoksaymak için try-except içine aldık
                msg = mav.recv_match(type='GLOBAL_POSITION_INT', blocking=True, timeout=1)
            except Exception as e:
                # Kütüphane kendi içinde hata verirse çökme, döngüye devam et
                continue

            if msg is None:
                continue

            current_lat = msg.lat / 1e7
            current_lon = msg.lon / 1e7
            current_heading = (msg.hdg / 100) if msg.hdg != 65535 else 0
            target_idx = min(idx + lookahead, len(waypoints) - 1)
            target_lat, target_lon, _ = waypoints[target_idx]

            dist = haversine(current_lat, current_lon, target_lat, target_lon)
            if dist < 1.5:
                print(f"[INFO] Nokta {idx+1} aşıldı, sıradaki hedefe geçiliyor.")
                idx += 1
                continue

            # Fonksiyon artık 3 değer döndürüyor
            steering, diff, target_bearing = calculate_steering_smooth(
                current_lat, current_lon, current_heading, target_lat, target_lon, idx)

            send_steering(sock, steering)

            # --- GÖRSELLEŞTİRME (DASHBOARD) ---
            
            # Ana tuvali oluştur (Harita + Panel)
            img = np.zeros((img_h, img_w, 3), dtype=np.uint8)
            img[:, :map_w] = base_map.copy() # Haritayı sola kopyala
            img[:, map_w:] = (40, 40, 40)    # Sağ paneli koyu gri yap

            # Araç ve Hedef Çizimi (Harita üzerinde)
            car_x, car_y = latlon_to_xy(current_lat, current_lon, lat_min, lat_max, lon_min, lon_max, map_w, map_h)
            tgt_x, tgt_y = latlon_to_xy(target_lat, target_lon, lat_min, lat_max, lon_min, lon_max, map_w, map_h)

            # Araç ile hedef arasına mesafe çizgisi
            cv2.line(img, (car_x, car_y), (tgt_x, tgt_y), (100, 100, 100), 1)
            cv2.circle(img, (car_x, car_y), 8, (0, 0, 255), -1) # Araç Kırmızı
            cv2.circle(img, (tgt_x, tgt_y), 8, (0, 255, 0), 2)  # Hedef Yeşil

            # Aracın Baktığı Yön Çizgisi (Heading)
            heading_len = 30
            heading_rad = math.radians(current_heading)
            hx = int(car_x + heading_len * math.sin(heading_rad))
            hy = int(car_y - heading_len * math.cos(heading_rad))
            cv2.line(img, (car_x, car_y), (hx, hy), (0, 0, 255), 2)

            # --- SAĞ PANEL VERİLERİ ---
            px = map_w + 20 # Metinlerin X eksenindeki başlangıç noktası
            
            cv2.putText(img, "CANLI TELEMETRI", (px, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
            cv2.line(img, (px, 50), (img_w - 20, 50), (255, 255, 255), 1)

            cv2.putText(img, f"Hedef İndeks: {target_idx} / {len(waypoints)}", (px, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
            cv2.putText(img, f"Hedefe Uzaklik: {dist:.2f} m", (px, 130), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)

            cv2.putText(img, f"Mevcut Yon (Hdg): {current_heading:.1f} deg", (px, 180), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
            cv2.putText(img, f"Hedef Aci (Brg): {target_bearing:.1f} deg", (px, 220), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)

            # Sapma Oranı Rengi (Küçük sapma Yeşil, Orta Sarı, Büyük Kırmızı)
            color_diff = (0, 255, 0) if abs(diff) < 15 else (0, 165, 255) if abs(diff) < 30 else (0, 0, 255)
            cv2.putText(img, f"Aci Sapmasi (Hata): {diff:.1f} deg", (px, 260), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color_diff, 2)
            
            cv2.putText(img, f"Direksiyon Komutu: {steering}", (px, 310), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 0), 2)

            # --- DİREKSİYON BAR GRAFİĞİ ---
            bar_y = 350
            bar_w = 340
            bar_h = 30
            center_x = px + bar_w // 2
            
            # Barın Dış Çerçevesi ve Merkez Çizgisi
            cv2.rectangle(img, (px, bar_y), (px + bar_w, bar_y + bar_h), (100, 100, 100), 2)
            cv2.line(img, (center_x, bar_y - 10), (center_x, bar_y + bar_h + 10), (255, 255, 255), 2)

            # Steering verisini piksellere oranlama (0-200 arası)
            steer_px = int((steering / 200.0) * bar_w)
            
            if steering > 100: # Sağa dönüş (Merkezden sağa doğru doldur)
                cv2.rectangle(img, (center_x, bar_y), (px + steer_px, bar_y + bar_h), (0, 255, 0), -1)
            elif steering < 100: # Sola dönüş (Soldan merkeze doğru doldur)
                cv2.rectangle(img, (px + steer_px, bar_y), (center_x, bar_y + bar_h), (0, 0, 255), -1)

            cv2.putText(img, "SOL", (px, bar_y + bar_h + 25), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
            cv2.putText(img, "SAG", (px + bar_w - 30, bar_y + bar_h + 25), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

            # Tek isimle çağırıyoruz, böylece tek pencerede güncellenir
            cv2.imshow(window_name, img)
            key = cv2.waitKey(1) & 0xFF
            if key == 27: # ESC'ye basılırsa çık
                break

    except KeyboardInterrupt:
        print("\n[INFO] Program kullanıcı tarafından durduruldu.")

    finally:
        send_steering(sock, 100)
        send_speed(sock, 500)
        sock.close()
        mav.close()
        cv2.destroyAllWindows()

if __name__ == "__main__":
    main()
