import os
import sys
import signal
import time
import socket
import datetime
import cv2

def signal_handler(sig, frame):
    sys.exit(0)

signal.signal(signal.SIGTERM, signal_handler)

def get_zed_camera():
    try:
        import pyzed.sl as sl
        zed = sl.Camera()
        init_params = sl.InitParameters()
        init_params.camera_resolution = sl.RESOLUTION.HD720 # 1280x720 piksel (Kaliteli Kayıt)
        init_params.camera_fps = 30
        init_params.set_from_serial_number(14913510)
        
        if zed.open(init_params) != sl.ERROR_CODE.SUCCESS:
            print("[HATA] ZED Kamera açılamadı.")
            return None, None
        print("[BILGI] ZED Kamera HD720 çözünürlükte video kaydı için başlatıldı.")
        return zed, sl
    except ImportError:
        print("[UYARI] 'pyzed' bulunamadı! ZED SDK kurunuz.")
        print("[UYARI] Test amaçlı varsayılan kamera (Webcam) açılıyor...")
        cap = cv2.VideoCapture(0)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_FPS, 30)
        return cap, None

def main():
    camera, sl_module = get_zed_camera()
    if not camera:
        return
    is_zed = (sl_module is not None)

    # UDP Video Aktarıcı (Launcher GUI için)
    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    launcher_addr = ("127.0.0.1", 5006)

    # Video Kayıt (VideoWriter) Kurulumu
    _BASE = os.path.dirname(os.path.abspath(__file__))
    _KAYIT = os.path.join(_BASE, "Kayitli-Veri")
    os.makedirs(_KAYIT, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = os.path.join(_KAYIT, f"ZED_KAYIT_{timestamp}.avi")
    fourcc = cv2.VideoWriter_fourcc(*'XVID')
    out_video = cv2.VideoWriter(filename, fourcc, 30.0, (1280, 720))

    print(f"\n=============================================")
    print(f"⏺ VİDEO KAYDI BAŞLADI: {filename}")
    print(f"=============================================\n")

    try:
        if is_zed:
            image_zed = sl_module.Mat()

        while True:
            frame = None
            if is_zed:
                if camera.grab() == sl_module.ERROR_CODE.SUCCESS:
                    camera.retrieve_image(image_zed, sl_module.VIEW.LEFT)
                    frame = image_zed.get_data()
                    if frame.shape[2] == 4:
                        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
            else:
                ret, frame_cap = camera.read()
                if not ret: break
                frame = frame_cap

            if frame is None:
                continue

            # 1. HAM GÖRÜNTÜYÜ DOSYAYA KAYDET
            out_video.write(frame)

            # 2. ÜZERİNE "REC" YAZISI EKLEYİP EKRANA (LAUNCHER'A) UDP İLE AKTAR
            # Ekrana giden kalitesini düşürüp boyutunu ufalttık ki ağı tıkamasın (sadece izleme için)
            disp_frame = cv2.resize(frame, (640, 360))
            
            # Zaman damgası ve yanıp sönen REC ibaresi
            record_blink = (int(time.time() * 2) % 2 == 0)
            if record_blink:
                cv2.circle(disp_frame, (30, 30), 8, (0, 0, 255), -1)
                cv2.putText(disp_frame, "REC", (45, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            
            # Ekrandaki izleme verisini %60 kaliteyle sıkıştır
            encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), 60] 
            ret, buffer = cv2.imencode('.jpg', disp_frame, encode_param)
            if ret:
                try:
                    udp_sock.sendto(buffer.tobytes(), launcher_addr)
                except Exception:
                    pass

    except KeyboardInterrupt:
        print("\n[BILGI] Kullanıcı tarafından durduruldu.")
    finally:
        out_video.release()
        udp_sock.close()
        if is_zed:
            camera.close()
        else:
            camera.release()
        print(f"[BILGI] ✅ VİDEO KAYDEDİLDİ: {filename}")

if __name__ == "__main__":
    main()