import numpy as np
import os

# --- AYARLAR ---
GIRIS_DOSYASI = "temiz_harita.xyz"  # Az once kaydettigin .xyz dosyasi
CIKIS_ISMI = "yarisma_haritasi"
COZUNURLUK = 0.05  # 5 cm piksel boyutu
# ----------------

def xyz_to_pgm():
    if not os.path.exists(GIRIS_DOSYASI):
        print(f"HATA: '{GIRIS_DOSYASI}' bulunamadi!")
        print("Lutfen CloudCompare'den 'temiz_harita.xyz' adinda kaydettiginden emin ol.")
        return

    print(f"--> '{GIRIS_DOSYASI}' dosyasi isleniyor...")
    
    points = []
    
    # XYZ dosyasini oku (Basliksiz, sadece sayilar)
    try:
        with open(GIRIS_DOSYASI, 'r', encoding='utf-8', errors='ignore') as f:
            for line in f:
                # Satiri temizle ve parcala
                parts = line.replace(',', ' ').split()
                
                # En az 3 sayi (X Y Z) var mi?
                if len(parts) >= 3:
                    try:
                        x = float(parts[0])
                        y = float(parts[1])
                        z = float(parts[2])
                        points.append([x, y, z])
                    except ValueError:
                        continue # Sayi degilse gec
    except Exception as e:
        print(f"Okuma hatasi: {e}")
        return

    pts = np.array(points)
    print(f"Toplam okunan nokta sayisi: {len(pts)}")

    if len(pts) == 0:
        print("UYARI: Hic nokta bulunamadi! Dosya bos mu?")
        return

    # Sinirlari bul
    min_x, max_x = np.min(pts[:, 0]), np.max(pts[:, 0])
    min_y, max_y = np.min(pts[:, 1]), np.max(pts[:, 1])

    print(f"Harita Alani: X[{min_x:.2f} : {max_x:.2f}] Y[{min_y:.2f} : {max_y:.2f}]")

    width = int(np.ceil((max_x - min_x) / COZUNURLUK)) + 10
    height = int(np.ceil((max_y - min_y) / COZUNURLUK)) + 10
    
    print(f"Resim Boyutu: {width}x{height} piksel")

    # Beyaz tuval (255)
    grid = np.ones((height, width), dtype=np.uint8) * 255
    
    # Haritaya dok
    sayac = 0
    for p in pts:
        # Z Ekseni Filtresi (Yerden 10cm ile 2m arasi engeller)
        if 0.1 < p[2] < 2.0: 
            px = int((p[0] - min_x) / COZUNURLUK)
            py = int((height - 1) - (p[1] - min_y) / COZUNURLUK)
            
            if 0 <= px < width and 0 <= py < height:
                grid[py, px] = 0 # Siyah (Engel)
                sayac += 1

    # PGM Kaydet
    with open(f"{CIKIS_ISMI}.pgm", 'wb') as pgmf:
        pgmf.write(f"P5\n{width} {height}\n255\n".encode())
        pgmf.write(grid.tobytes())

    # YAML Kaydet
    with open(f"{CIKIS_ISMI}.yaml", 'w') as yamlf:
        yamlf.write(f"image: {CIKIS_ISMI}.pgm\n")
        yamlf.write(f"resolution: {COZUNURLUK}\n")
        yamlf.write(f"origin: [{min_x}, {min_y}, 0.0]\n")
        yamlf.write("negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n")
    
    print(f"\nISLEM BASARILI! 🏁")
    print(f"Olusan dosyalar: {CIKIS_ISMI}.pgm ve {CIKIS_ISMI}.yaml")

if __name__ == "__main__":
    xyz_to_pgm()
