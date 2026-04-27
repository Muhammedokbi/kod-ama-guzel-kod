import socket
import csv
import math
import time
import random
import threading
import cv2
import numpy as np
import os
from pymavlink import mavutil

# ── HIZ KOMUTLARI ──────────────────────────────────────
# Donanım protokolü: 'SN<deger>\n'   (steering ve speed ikisi de aynı yapıyı kullanır)
# 100 = direksiyon merkez. Hız değerleri: 600 = ileri, 500 = dur/dur-yavaşla.
SPEED_FORWARD = 600   # engel yokken
SPEED_STOP    = 500   # engel anında

# ── ENGEL DİNLEME (UDP 12347 — engel.py yayını) ────────
# engel.py min_dist'i (metre) string olarak yayınlar. 999 = engel yok placeholder.
# ESIK altına düşülürse araç durur, eşik üstüne çıkınca tekrar SPEED_FORWARD gönderir.
ENGEL_UDP_PORT = 12347
ENGEL_ESIK_M   = float(os.environ.get("ENGEL_ESIK", "4.0"))
# Mesafe son güncellemeden bu kadar saniye geçtiyse "veri yok" sayılır
# (engel.py kapanmışsa süresiz "engel var" durumunda kalmayalım)
ENGEL_VERI_TIMEOUT_S = 1.5


class EngelDinleyici:
    """engel.py'nin UDP 12347'ye yayınladığı min mesafeyi arka planda dinler.
    .var_mi() → (engel_var: bool, son_mesafe_m: float).  Veri stale ise engel yok."""

    def __init__(self, port=ENGEL_UDP_PORT, esik_m=ENGEL_ESIK_M):
        self.port  = port
        self.esik  = esik_m
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            self._sock.bind(("127.0.0.1", port))
        except OSError as e:
            print(f"[ENGEL] UDP {port} dinlenemedi: {e}")
            self._sock = None
        self._sock_lock = threading.Lock()
        self._last_dist = 999.0
        self._last_ts   = 0.0
        self._run = True
        if self._sock:
            t = threading.Thread(target=self._loop, daemon=True)
            t.start()
            print(f"[ENGEL] Dinleyici başladı (UDP {port}, eşik {self.esik:.1f}m)")

    def _loop(self):
        if not self._sock:
            return
        while self._run:
            try:
                self._sock.settimeout(0.5)
                data, _ = self._sock.recvfrom(64)
                try:
                    d = float(data.decode("utf-8", errors="ignore").strip())
                except ValueError:
                    continue
                with self._sock_lock:
                    self._last_dist = d
                    self._last_ts   = time.time()
            except socket.timeout:
                continue
            except OSError:
                break

    def var_mi(self):
        """(engel_var, son_mesafe) döndürür. Veri stale ise engel yok sayılır."""
        with self._sock_lock:
            d = self._last_dist
            yas = time.time() - self._last_ts
        # Hiç veri gelmediyse, ya da engel.py kapandıysa: engel yok say
        if self._last_ts == 0.0 or yas > ENGEL_VERI_TIMEOUT_S:
            return False, d
        # 999 placeholder = engel yok
        if d >= 100.0:
            return False, d
        return d < self.esik, d

    def kapat(self):
        self._run = False
        try:
            if self._sock:
                self._sock.close()
        except Exception:
            pass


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

    # Engel dinleyici (engel.py UDP yayınını arka planda izler)
    engel_din = EngelDinleyici()

    # Başlangıçta ileri komutu gönder
    send_speed(sock, SPEED_FORWARD)
    print(f"[INFO] Başlangıç hız komutu: {SPEED_FORWARD}")

    idx = 0
    lookahead = 5
    durum = "temiz"   # "temiz" | "engel"  — state machine

    try:
        while idx < len(waypoints):
            msg = mav.recv_match(type='GLOBAL_POSITION_INT', blocking=True, timeout=1)
            if msg is None:
                print("[WARN] MAVLink mesajı alınamadı.")
                continue

            current_lat = msg.lat / 1e7
            current_lon = msg.lon / 1e7
            current_heading = (msg.hdg / 100) if msg.hdg != 65535 else 0

            # ── ENGEL KONTROLÜ ─────────────────────────────────────
            engel_var, son_dist = engel_din.var_mi()

            if engel_var and durum == "temiz":
                # Geçiş: temiz → engel  ⇒ HEMEN DUR
                durum = "engel"
                send_speed(sock, SPEED_STOP)
                print(f"[ENGEL] ⚠ Engel algılandı ({son_dist:.2f}m). Hız → {SPEED_STOP} (DUR)")

            elif (not engel_var) and durum == "engel":
                # Geçiş: engel → temiz ⇒ tekrar ileri
                durum = "temiz"
                send_speed(sock, SPEED_FORWARD)
                print(f"[ENGEL] ✓ Yol temizlendi. Hız → {SPEED_FORWARD} (İLERİ), waypoint takibi devam.")

            # ── ENGEL VARKEN: araç durmuş, waypoint ilerletme ve direksiyon güncelleme YOK
            if durum == "engel":
                # Periyodik DUR komutunu yine de gönder ki donanım son komutta kalmasın
                # (her döngüde değil, ~her 0.5sn'de bir yeterli)
                if int(time.time() * 2) != getattr(main, "_son_dur_tik", -1):
                    send_speed(sock, SPEED_STOP)
                    main._son_dur_tik = int(time.time() * 2)
                # Konsola durum yaz
                print(f"[BEKLE] Konum: ({current_lat:.7f},{current_lon:.7f}) | "
                      f"engel mesafesi: {son_dist:.2f}m  ", end='\r')
                # Görüntüyü yine güncelleyelim (turuncu uyarı kareli)
                img = map_img.copy()
                car_x, car_y = latlon_to_xy(current_lat, current_lon, lat_min, lat_max, lon_min, lon_max, img_w, img_h)
                cv2.circle(img, (car_x, car_y), 8, (0, 165, 255), -1)
                cv2.putText(img, f"ENGEL {son_dist:.2f}m", (10, 30),
                            cv2.FONT_HERSHEY_DUPLEX, 0.7, (0, 165, 255), 2)
                cv2.imshow("Araç ve Rota", img)
                if cv2.waitKey(1) & 0xFF == 27:
                    break
                continue

            # ── ENGEL YOK: normal waypoint takibi ──────────────────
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
        print("\n[INFO] Program kullanıcı tarafından durduruldu.")

    finally:
        try: engel_din.kapat()
        except Exception: pass
        send_steering(sock, 100)
        send_speed(sock, SPEED_STOP)
        sock.close()
        mav.close()
        cv2.destroyAllWindows()

if __name__ == "__main__":
    main()
