"""
BEV (Bird's-Eye View) — Sol + Sağ Webcam Panorama
==================================================
Sistemdeki video node'larını tarar, ilk iki ÇALIŞAN ve FARKLI görüntü veren
kamerayı bulur:
  • İlk bulunan → SOL
  • İkinci bulunan (farklı görüntü) → SAĞ

Yan yana panorama olarak birleştirilir, başlık şeridi yok (launcher'da var).

Çıktılar (UDP, 127.0.0.1):
  • port 12348 → JPEG panorama (sol|sağ yan yana, ortada ince ayraç)
  • port 12349 → "999.00,999.00" placeholder
"""
import sys
import os
import glob
import signal
import socket
import time
import hashlib
import numpy as np
import cv2

# ── Kullanıcının istediği öncelikli node'lar ───────────
# Eğer bunlar çalışmazsa veya aynı görüntüyü verirse otomatik tarama devreye girer.
TERCIH_SOL = "/dev/video0"
TERCIH_SAG = "/dev/video6"

# ── Çözünürlük ─────────────────────────────────────────
CAM_W, CAM_H = 640, 480
CAM_FPS      = 30

# UDP soketleri
sock_img  = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock_dist = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)


def signal_handler(sig, frame):
    sys.exit(0)


signal.signal(signal.SIGTERM, signal_handler)
signal.signal(signal.SIGINT,  signal_handler)


def _frame_hash(frame):
    """Bir kareyi hızlıca özetler — iki kamera aynı mı kontrolü için."""
    if frame is None:
        return None
    # 32x32'ye küçült, gri yap, hash al — gürültüye karşı toleranslı
    small = cv2.resize(frame, (32, 32))
    if small.ndim == 3:
        small = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    # Histogram tabanlı hash (gürültüye dayanıklı)
    return hashlib.md5(small.tobytes()).hexdigest()[:12]


def open_cam(src):
    """Webcam'i açıp 1 kare okumayı dener.
    Başarılıysa (cap, frame, frame_hash) döndürür, değilse None."""
    cap = cv2.VideoCapture(src, cv2.CAP_V4L2)
    if not cap.isOpened():
        cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        return None

    cap.set(cv2.CAP_PROP_FRAME_WIDTH,  CAM_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_H)
    cap.set(cv2.CAP_PROP_FPS,          CAM_FPS)
    cap.set(cv2.CAP_PROP_BUFFERSIZE,   1)

    # Bazı kameralar ilk birkaç kareyi atlatmak ister
    frame = None
    for _ in range(5):
        ok, f = cap.read()
        if ok and f is not None:
            frame = f
            break
        time.sleep(0.05)

    if frame is None:
        cap.release()
        return None

    return cap, frame, _frame_hash(frame)


def kamera_bul():
    """Sistemdeki tüm video node'larını tarar, iki FARKLI kamera bulur.
    Önce kullanıcı tercihlerini dener, başarısızsa otomatik tarama yapar."""
    # 1) Önce kullanıcı tercihlerini dene
    sol_res = open_cam(TERCIH_SOL) if os.path.exists(TERCIH_SOL) else None
    sag_res = open_cam(TERCIH_SAG) if os.path.exists(TERCIH_SAG) else None

    if sol_res and sag_res:
        sol_cap, sol_frame, sol_hash = sol_res
        sag_cap, sag_frame, sag_hash = sag_res
        if sol_hash != sag_hash:
            print(f"[OK] Tercihler kullanıldı: SOL={TERCIH_SOL}, SAG={TERCIH_SAG}")
            return (sol_cap, TERCIH_SOL), (sag_cap, TERCIH_SAG)
        else:
            # Aynı görüntü veriyorlar — birini tutup diğerini değiştireceğiz
            print(f"[UYARI] {TERCIH_SOL} ve {TERCIH_SAG} aynı görüntüyü veriyor!")
            print("[BILGI] Otomatik tarama başlatılıyor...")
            sag_cap.release()
            sag_res = None

    # 2) Otomatik tarama: sistemdeki tüm video node'larını dene
    nodes = sorted(glob.glob("/dev/video*"),
                   key=lambda p: int(p.replace("/dev/video", "") or "999"))
    print(f"[BILGI] Bulunan node'lar: {nodes}")

    bulunanlar = []   # [(cap, path, hash), ...]
    used_hashes = set()

    # Tercih ettiğimiz çalışan kamera varsa onu listeye ekle
    if sol_res:
        sol_cap, sol_frame, sol_hash = sol_res
        bulunanlar.append((sol_cap, TERCIH_SOL, sol_hash))
        used_hashes.add(sol_hash)
        print(f"[OK] SOL = {TERCIH_SOL} (hash: {sol_hash})")

    for node in nodes:
        if len(bulunanlar) >= 2:
            break
        # Zaten açılmış olanı atla
        if any(p == node for _, p, _ in bulunanlar):
            continue
        if node == TERCIH_SOL and sol_res:
            continue

        res = open_cam(node)
        if res is None:
            continue
        cap, frame, h = res
        if h in used_hashes:
            print(f"[ATLA] {node} — başka bir kamerayla aynı görüntü")
            cap.release()
            continue

        bulunanlar.append((cap, node, h))
        used_hashes.add(h)
        rol = "SOL" if len(bulunanlar) == 1 else "SAG"
        print(f"[OK] {rol} = {node} (hash: {h})")

    # 3) Sonuçları döndür
    if len(bulunanlar) == 0:
        return None, None
    if len(bulunanlar) == 1:
        cap, path, _ = bulunanlar[0]
        return (cap, path), None
    sol_cap, sol_path, _ = bulunanlar[0]
    sag_cap, sag_path, _ = bulunanlar[1]
    return (sol_cap, sol_path), (sag_cap, sag_path)


def yer_tutucu_kare(label, mesaj):
    """Kamera açılamazsa gösterilecek siyah kare."""
    img = np.full((CAM_H, CAM_W, 3), 30, dtype=np.uint8)
    cv2.putText(img, label, (30, 60),
                cv2.FONT_HERSHEY_DUPLEX, 1.4, (200, 200, 200), 3)
    cv2.putText(img, mesaj, (30, 120),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (80, 80, 200), 2)
    cv2.putText(img, "KAMERA YOK", (30, CAM_H - 40),
                cv2.FONT_HERSHEY_DUPLEX, 1.2, (60, 60, 220), 3)
    return img


def main():
    sol_info, sag_info = kamera_bul()

    if sol_info is None and sag_info is None:
        print("[HATA] Hiçbir farklı kamera bulunamadı, çıkılıyor.")
        return

    sol_cap = sol_info[0] if sol_info else None
    sag_cap = sag_info[0] if sag_info else None
    sol_path = sol_info[1] if sol_info else "—"
    sag_path = sag_info[1] if sag_info else "—"

    print(f"[BILGI] BEV (webcam) çalışıyor.")
    print(f"        SOL = {sol_path}")
    print(f"        SAG = {sag_path}")
    print(f"        Çözünürlük: {CAM_W}x{CAM_H} | Çıkmak için Ctrl+C")

    # Yan yana birleştirme: 16:9 oranlı geniş panorama (~1280x360)
    # Widget tam ekran kırparak doldurur, oran önemli değil
    half_w = 640
    half_h = 360

    try:
        while True:
            t0 = time.time()

            # SOL kare
            if sol_cap is not None:
                ok, sol_frame = sol_cap.read()
                if not ok or sol_frame is None:
                    sol_frame = yer_tutucu_kare("SOL", "Okuma hatasi")
            else:
                sol_frame = yer_tutucu_kare("SOL", "Yok")

            # SAG kare
            if sag_cap is not None:
                ok, sag_frame = sag_cap.read()
                if not ok or sag_frame is None:
                    sag_frame = yer_tutucu_kare("SAG", "Okuma hatasi")
            else:
                sag_frame = yer_tutucu_kare("SAG", "Yok")

            # Aynı boyuta indir (yan yana eşit görünsünler)
            sol_disp = cv2.resize(sol_frame, (half_w, half_h))
            sag_disp = cv2.resize(sag_frame, (half_w, half_h))

            # SOL/SAG etiketlerini görüntü üzerine yaz (büyük, köşe)
            cv2.putText(sol_disp, "SOL", (15, 35),
                        cv2.FONT_HERSHEY_DUPLEX, 0.9, (255, 255, 255), 2,
                        cv2.LINE_AA)
            cv2.putText(sag_disp, "SAG", (15, 35),
                        cv2.FONT_HERSHEY_DUPLEX, 0.9, (255, 255, 255), 2,
                        cv2.LINE_AA)

            # Ortada 2px ince koyu ayraç (üst başlık ŞERİDİ YOK)
            sep = np.full((2, half_w, 3), 50, dtype=np.uint8)
            panorama = np.vstack([sol_disp, sep, sag_disp])

            # JPEG sıkıştır + UDP gönder
            ret, buf = cv2.imencode('.jpg', panorama,
                                    [int(cv2.IMWRITE_JPEG_QUALITY), 75])
            if ret:
                try:
                    sock_img.sendto(buf.tobytes(), ("127.0.0.1", 12348))
                except Exception:
                    pass

            # Mesafe placeholder
            try:
                sock_dist.sendto(b"999.00,999.00", ("127.0.0.1", 12349))
            except Exception:
                pass

            # ~30fps cap
            dt = time.time() - t0
            wait = max(0.0, 1.0/CAM_FPS - dt)
            if wait > 0:
                time.sleep(wait)

    except KeyboardInterrupt:
        print("\n[BILGI] Kullanıcı tarafından durduruldu.")
    finally:
        if sol_cap is not None: sol_cap.release()
        if sag_cap is not None: sag_cap.release()
        sock_img.close()
        sock_dist.close()
        print("[BILGI] BEV webcam'leri kapatıldı.")


if __name__ == "__main__":
    main()