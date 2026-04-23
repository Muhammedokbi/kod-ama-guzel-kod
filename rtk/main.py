import socket
import csv
import math
import time
import random
import cv2
import numpy as np
import os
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
    return max(0, min(200, steering_val))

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
    x = int((lon - lon_min) / (lon_max - lon_min) * img_w)
    y = int((lat_max - lat) / (lat_max - lat_min) * img_h)
    return x, y

def main():
    TCP_IP = os.environ.get("TCP_IP", "192.168.1.126")
    TCP_PORT = int(os.environ.get("TCP_PORT", "12345"))
    MAV_PORT = os.environ.get("GPS_PORT", "/dev/ttyACM0")

    # Waypoint dosyasını önce Kayitli-Veri/ altında, yoksa kök dizinde ara
    _BASE = os.path.dirname(os.path.abspath(__file__))
    _wp_candidates = [
        os.path.join(_BASE, "Kayitli-Veri", "canli_log.csv"),
        os.path.join(_BASE, "canli_log.csv"),
        "canli_log.csv",
    ]
    wp_path = next((p for p in _wp_candidates if os.path.exists(p)), None)
    if not wp_path:
        print("[ERROR] canli_log.csv hicbir yerde bulunamadi.")
        return
    print(f"[INFO] Waypoint dosyasi: {wp_path}")
    waypoints = read_waypoints(wp_path)
    if not waypoints:
        print("[ERROR] Waypoints bos veya bulunamadi.")
        return

    lats = [wp[0] for wp in waypoints]
    lons = [wp[1] for wp in waypoints]
    lat_min, lat_max = min(lats), max(lats)
    lon_min, lon_max = min(lons), max(lons)

    img_w, img_h = 800, 600
    map_img = np.zeros((img_h, img_w, 3), dtype=np.uint8)
    map_img[:] = (30, 30, 30)

    for lat, lon, _ in waypoints:
        x, y = latlon_to_xy(lat, lon, lat_min, lat_max, lon_min, lon_max, img_w, img_h)
        cv2.circle(map_img, (x, y), 3, (0, 255, 255), -1)

    mav = mavutil.mavlink_connection(MAV_PORT, baud=57600)
    print("[INFO] MAVLink bağlantısı kuruldu.")

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect((TCP_IP, TCP_PORT))
    print("[INFO] TCP bağlantısı kuruldu.")

    speed_forward = 750
    send_speed(sock, speed_forward)

    idx = 0
    lookahead = 5

    try:
        while idx < len(waypoints):
            msg = mav.recv_match(type='GLOBAL_POSITION_INT', blocking=True, timeout=1)
            if msg is None:
                print("[WARN] MAVLink mesajı alınamadı.")
                continue

            current_lat = msg.lat / 1e7
            current_lon = msg.lon / 1e7
            current_heading = (msg.hdg / 100) if msg.hdg != 65535 else 0

            target_idx = min(idx + lookahead, len(waypoints) - 1)
            target_lat, target_lon, _ = waypoints[target_idx]

            dist = haversine(current_lat, current_lon, target_lat, target_lon)
            if dist < 1.5:
                print(f"[INFO] Nokta {idx+1} ({target_lat}, {target_lon}) aşıldı, sıradaki hedefe geçiliyor.")
                idx += 1
                continue

            # Sadece güvenli ve dinamik hesaplama devrede
            steering = calculate_steering_smooth(current_lat, current_lon, current_heading, target_lat, target_lon, idx)

            send_steering(sock, steering)

            print(f"[DEBUG] Konum: ({current_lat:.7f},{current_lon:.7f}), Heading: {current_heading:.1f}, "
                  f"Hedef idx: {target_idx}, Uzaklık: {dist:.2f}m, Direksiyon: {steering}")

            # Feedbackleri oku
            sock.settimeout(0.01)
            try:
                data = sock.recv(1024)
                if data:
                    text = data.decode(errors='ignore')
                    for fb_line in text.split('\n'):
                        cleaned = fb_line.strip()
                        if cleaned:
                            print(f"[FB] {cleaned}")
            except (socket.timeout, BlockingIOError):
                pass
            sock.settimeout(None)

            img = map_img.copy()
            car_x, car_y = latlon_to_xy(current_lat, current_lon, lat_min, lat_max, lon_min, lon_max, img_w, img_h)
            tgt_x, tgt_y = latlon_to_xy(target_lat, target_lon, lat_min, lat_max, lon_min, lon_max, img_w, img_h)

            cv2.circle(img, (car_x, car_y), 8, (0, 0, 255), -1)
            cv2.circle(img, (tgt_x, tgt_y), 8, (0, 255, 0), 2)

            heading_len = 30
            heading_rad = math.radians(current_heading)
            hx = int(car_x + heading_len * math.sin(heading_rad))
            hy = int(car_y - heading_len * math.cos(heading_rad))
            cv2.line(img, (car_x, car_y), (hx, hy), (0, 0, 255), 2)

            cv2.imshow("Araç ve Rota", img)
            key = cv2.waitKey(1) & 0xFF
            if key == 27:
                break

    except KeyboardInterrupt:
        print("[INFO] Program kullanıcı tarafından durduruldu.")

    finally:
        send_steering(sock, 100)
        send_speed(sock, 500)
        sock.close()
        mav.close()
        cv2.destroyAllWindows()

if __name__ == "__main__":
    main()