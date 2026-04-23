import sys
import signal
import pyzed.sl as sl
import cv2
import numpy as np
import socket

# UDP Soketi (Görüntü ve Mesafe için)
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock_dist = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

# --- Ayarlar ---
serial_number = 14913510
roi_x, roi_y, roi_w, roi_h = 0, 500, 1280, 150
y_noktasi = 50
ort_depth = 10

# Komut satırından mesafe eşiği al (varsayılan 4.0m)
ENGEL_MESAFE = float(sys.argv[1]) if len(sys.argv) > 1 else 4.0

def signal_handler(sig, frame):
    sys.exit(0)

signal.signal(signal.SIGTERM, signal_handler)

def main():
    # ZED Kamera Ayarları
    zed = sl.Camera()
    init_params = sl.InitParameters()
    init_params.camera_resolution = sl.RESOLUTION.HD720
    init_params.depth_mode = sl.DEPTH_MODE.NEURAL
    init_params.coordinate_units = sl.UNIT.METER  # Metre cinsinden ölçüm
    init_params.camera_fps = 30
    init_params.set_from_serial_number(serial_number)

    # Kamerayı Aç
    if zed.open(init_params) != sl.ERROR_CODE.SUCCESS:
        print("Kamera açılamadı!")
        return

    # Bellek ayırma
    image_sl = sl.Mat()
    depth_map_sl = sl.Mat()

    print(f"Kamera çalışıyor. Engel eşiği: {ENGEL_MESAFE:.1f}m | Çıkmak için 'q' tuşuna basın.")

    try:
        while True:
            if zed.grab() == sl.ERROR_CODE.SUCCESS:
                # Görüntüleri al
                zed.retrieve_image(image_sl, sl.VIEW.LEFT)
                zed.retrieve_measure(depth_map_sl, sl.MEASURE.DEPTH)

                # OpenCV formatına çevir (get_data() numpy dizisi döndürür)
                cv_image = image_sl.get_data()
                cv_depth = depth_map_sl.get_data()

                # ROI (İlgi Alanı) Kesme
                roi_depth = cv_depth[roi_y : roi_y + roi_h, roi_x : roi_x + roi_w]
                
                colors = []
                min_dist = 999.0
                # Engel Tespiti Döngüsü
                for i in range(400, roi_w - 400, 40):
                    distance = roi_depth[y_noktasi, i]
                    
                    if np.isnan(distance) or np.isinf(distance):
                        distance = 10.0
                        
                    if distance < min_dist:
                        min_dist = distance

                    # Mesafe Kontrolü ve Renk Belirleme
                    if distance < ENGEL_MESAFE * 0.625:   # tehlike: eşiğin %62.5'i (4m→2.5m oranı korunur)
                        color = (0, 0, 255)    # Kırmızı (Tehlike)
                    elif distance < ENGEL_MESAFE:
                        color = (0, 255, 255)  # Sarı (Uyarı)
                    else:
                        color = (0, 255, 0)    # Yeşil (Güvenli)
                    
                    colors.append(color)

                    # Görselleştirme (ROI üzerine çizim) - Daha büyük ve belirgin
                    cv2.circle(cv_image[roi_y : roi_y + roi_h, :], (i, y_noktasi), 12, color, -1)
                    cv2.putText(cv_image[roi_y : roi_y + roi_h, :], f"{distance:.1f}m", 
                                (i - 15, y_noktasi - 20), cv2.FONT_HERSHEY_DUPLEX, 0.7, (255, 255, 255), 2)

                # Engel varsa ekrana büyük uyarı yazısı ekle
                if min_dist < ENGEL_MESAFE:
                    cv2.putText(cv_image, f"ENGEL TESPIT EDILDI: {min_dist:.1f}m", 
                                (50, 100), cv2.FONT_HERSHEY_DUPLEX, 1.5, (0, 0, 255), 4)

                # Minimum mesafeyi UDP ile launcher'a gönder (Lidar haritası için)
                try:
                    sock_dist.sendto(str(min_dist).encode('utf-8'), ("127.0.0.1", 12347))
                except:
                    pass

                # Konsola durum yazdır
                if (0, 0, 255) in colors:
                    print(f"DURUM: Engel var! ({ENGEL_MESAFE*0.625:.1f}m altı)    ", end='\r')
                elif (0, 255, 255) in colors:
                    print(f"DURUM: Dikkat! Engel yaklaşıyor ({ENGEL_MESAFE:.1f}m)", end='\r')
                else:
                    print("DURUM: Yol temiz.                             ", end='\r')

                # Ekranda göstermek yerine UDP ile launcher'a gönder
                if cv_image.shape[2] == 4:
                    cv_image_bgr = cv2.cvtColor(cv_image, cv2.COLOR_BGRA2BGR)
                else:
                    cv_image_bgr = cv_image
                
                disp = cv2.resize(cv_image_bgr, (640, 360))
                ret, buf = cv2.imencode('.jpg', disp, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                if ret:
                    try:
                        sock.sendto(buf.tobytes(), ("127.0.0.1", 12346))
                    except Exception:
                        pass

            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
    finally:
        zed.close()
        cv2.destroyAllWindows()

if __name__ == "__main__":
    main()
