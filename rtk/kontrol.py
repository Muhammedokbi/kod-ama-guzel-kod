"""
GACA Sistem Kontrol
===================
Sistemin sağlık durumunu tek komutla kontrol eder:
- Python bağımlılıkları yüklü mü?
- Ollama servisi çalışıyor mu, llama3 kurulu mu?
- Kayitli-Veri klasörü ve içeriği
- Dataset boyutu ve son 3 örnek
- GPS/IMU kayıt dosyaları durumu

Kullanım:
    python3 kontrol.py
"""

import os
import sys
import json
import glob
import datetime as dt

BASE = os.path.dirname(os.path.abspath(__file__))
KAYIT = os.path.join(BASE, "Kayitli-Veri")


def h(msg):
    print("\n" + "=" * 60)
    print(" " + msg)
    print("=" * 60)


def ok(msg):  print(f"  ✓ {msg}")
def fail(msg): print(f"  ✗ {msg}")
def warn(msg): print(f"  ! {msg}")


def check_deps():
    h("1) Python bağımlılıkları")
    mods = {
        "requests": "pip install requests (Ollama için)",
        "pandas":   "pip install pandas (telemetri okuma için hızlı, opsiyonel)",
        "cv2":      "pip install opencv-python (kamera/görüntü için)",
        "numpy":    "pip install numpy",
        "pymavlink":"pip install pymavlink (MAVLink GPS için)",
        "serial":   "pip install pyserial (COM port seçimi için)",
        "PyQt5":    "pip install PyQt5 (launcher arayüzü için)",
    }
    eksik = []
    bozuk = []
    for m, install in mods.items():
        try:
            __import__(m)
            ok(f"{m}")
        except ImportError:
            fail(f"{m:12} yok → {install}")
            eksik.append(m)
        except Exception as e:
            # Modül yüklü ama import sırasında hata (ör. numpy/pandas ABI çakışması)
            fail(f"{m:12} BOZUK → {type(e).__name__}: {str(e)[:80]}")
            bozuk.append((m, str(e)[:120]))
    # Özel tanı: pandas + numpy uyumsuzluğu
    if any(m == "pandas" for m, _ in bozuk):
        warn("")
        warn("Pandas bozuk görünüyor. Büyük ihtimalle numpy ile sürüm uyumsuzluğu.")
        warn("Çözüm (tercih sırasıyla):")
        warn("  1) pip install --upgrade --force-reinstall numpy pandas")
        warn("  2) python3 -m pip install --user 'numpy<2' 'pandas>=2.1'")
        warn("  3) Sistem pandas'ı yerine user pip ile yükle:")
        warn("     sudo apt remove python3-pandas python3-numpy")
        warn("     pip3 install --user numpy pandas")
        warn("NOT: gaca_ai.py pandas olmadan da çalışır (manuel CSV okuma devrede).")
    return eksik, bozuk


def check_ollama():
    h("2) Ollama servisi")
    try:
        import requests
    except ImportError:
        warn("requests kurulu değil — Ollama kontrolü atlandı (sistem yine fallback ile çalışır)")
        return False
    try:
        r = requests.get("http://localhost:11434/api/tags", timeout=3)
        if r.status_code == 200:
            ok("Ollama servisi çalışıyor (localhost:11434)")
            models = r.json().get("models", [])
            model_names = [m.get("name", "") for m in models]
            if any("llama3" in n for n in model_names):
                ok(f"llama3 modeli yüklü ({', '.join(model_names)})")
                return True
            else:
                warn(f"llama3 yok. Yüklü modeller: {model_names or '(hiç yok)'}")
                warn("Kurulum: ollama pull llama3")
                return False
        else:
            fail(f"Ollama servisi yanıt verdi ama durum kodu {r.status_code}")
            return False
    except Exception as e:
        warn(f"Ollama kapalı: {e}")
        warn("Başlatmak için: ollama serve  (sonra başka terminalde: ollama pull llama3)")
        warn("NOT: Ollama yokken sistem fallback ile çalışır, dataset yine üretilir.")
        return False


def check_klasor():
    h("3) Kayitli-Veri klasörü")
    if not os.path.isdir(KAYIT):
        warn(f"{KAYIT} yok — ilk çalıştırmada otomatik oluşturulacak")
        return {}
    ok(f"Klasör: {KAYIT}")
    dosyalar = os.listdir(KAYIT)
    if not dosyalar:
        warn("Klasör boş — henüz hiçbir şey kaydedilmedi")
        return {}

    bilgi = {}
    for f in sorted(dosyalar):
        p = os.path.join(KAYIT, f)
        if os.path.isfile(p):
            boyut = os.path.getsize(p)
            mtime = dt.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")
            ok(f"{f:40}  {boyut:>10,} byte  {mtime}")
            bilgi[f] = (boyut, mtime)
    return bilgi


def check_dataset():
    h("4) AI Dataset durumu")
    path = os.path.join(KAYIT, "gaca_finetune_dataset.jsonl")
    if not os.path.exists(path):
        warn("Henüz dataset yok. Launcher'ı (veya gaca_ai.py'yi) çalıştır.")
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except Exception as e:
        fail(f"Dataset okunamadı: {e}")
        return 0

    ok(f"Toplam örnek: {len(lines)}")
    if not lines:
        warn("Dataset dosyası var ama boş.")
        return 0

    # Etiket dağılımı
    etiketler = {}
    kaynaklar = {}
    for line in lines:
        try:
            d = json.loads(line)
            et = d.get("meta", {}).get("etiket", "bilinmiyor")
            ks = d.get("meta", {}).get("kaynak", "bilinmiyor")
            etiketler[et] = etiketler.get(et, 0) + 1
            kaynaklar[ks] = kaynaklar.get(ks, 0) + 1
        except Exception:
            pass

    print("\n  Etiket dağılımı:")
    for et, n in sorted(etiketler.items(), key=lambda x: -x[1]):
        print(f"    {et:25} {n:>5}")

    print("\n  Kaynak dağılımı:")
    for ks, n in sorted(kaynaklar.items(), key=lambda x: -x[1]):
        print(f"    {ks:25} {n:>5}")

    # Son 3 örnek
    print("\n  Son 3 örnek çıktısı:")
    for line in lines[-3:]:
        try:
            d = json.loads(line)
            t = d.get("meta", {}).get("tarih", "")
            o = (d.get("output", "") or "")[:100]
            print(f"    [{t}] {o}")
        except Exception:
            pass
    return len(lines)


def check_kaynaklar():
    h("5) Telemetri kaynakları")
    # GPS
    found = False
    for pat in ("surekli_gps_kayit_*.csv", "canli_log.csv"):
        hits = glob.glob(os.path.join(BASE, pat)) + glob.glob(os.path.join(KAYIT, pat))
        for h_ in hits:
            try:
                n = sum(1 for _ in open(h_, encoding="utf-8")) - 1  # başlık hariç
                ok(f"GPS: {os.path.relpath(h_, BASE)}  ({n} satır)")
                found = True
            except Exception as e:
                warn(f"{h_} okunamadı: {e}")
    if not found:
        warn("Hiç GPS kaydı yok (ikili.py veya surekli_gps_kayit_*.csv)")
        warn("Sistem yine fallback ile 'bekleme_idle' etiketli örnekler üretir.")

    # IMU
    imu = glob.glob(os.path.join(BASE, "IMU_*.csv")) + glob.glob(os.path.join(KAYIT, "IMU_*.csv"))
    if imu:
        for f in imu:
            try:
                n = sum(1 for _ in open(f, encoding="utf-8")) - 1
                ok(f"IMU: {os.path.relpath(f, BASE)}  ({n} satır)")
            except Exception:
                pass
    else:
        warn("IMU kaydı yok")


def main():
    print(f"\nGACA Sistem Kontrol — {dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Dizin: {BASE}")

    eksik, bozuk = check_deps()
    ollama_ok = check_ollama()
    check_klasor()
    ds_n = check_dataset()
    check_kaynaklar()

    h("ÖZET")
    if eksik:
        warn(f"Eksik bağımlılık: {', '.join(eksik)}")
    if bozuk:
        warn(f"Bozuk (import hatası verdi): {', '.join(m for m, _ in bozuk)}")
    if not eksik and not bozuk:
        ok("Tüm bağımlılıklar yüklü ve sağlam")
    if ollama_ok:
        ok("Ollama + llama3 hazır — LLM modunda çalışıyor")
    else:
        warn("Ollama hazır değil — fallback modunda çalışıyor (dataset yine büyür)")
    if ds_n > 0:
        ok(f"Dataset aktif ({ds_n} örnek)")
    else:
        warn("Dataset henüz boş — launcher/gaca_ai çalıştırılınca dolmaya başlayacak")

    print()


if __name__ == "__main__":
    main()