"""
GACA AI — Canlı Analiz + Otomatik Fine-Tune Dataset Üreteci (v2)
================================================================
DEĞİŞİKLİKLER (v2):
- Tüm çıktılar 'Kayitli-Veri/' klasörüne yazılır (otomatik oluşturulur)
- Ollama/llama3 yoksa da çalışır: kural-tabanlı fallback ile dataset üretir
- canli_log.csv de fallback GPS kaynağı olarak okunur
- Dataset sıfır kalma sorunu çözüldü (gevşetilmiş eşik + fallback özetleyici)
- Her aşama açık log'lanır → neden veri üretildi/üretilmedi net görünür

Kullanım:
    python3 gaca_ai.py                   # interaktif sohbet
    python3 gaca_ai.py --tek             # tek seferlik anlık analiz
    python3 gaca_ai.py --sadece-dataset  # sadece dataset toplasın

Çıktı dosyaları (hepsi Kayitli-Veri/ altında):
    gaca_finetune_dataset.jsonl   → Fine-tune için hazır veri
    gaca_analiz_log.txt           → İnsan-okur analiz geçmişi
    gaca_ai_hata.log              → Sorun çıkarsa detay log
"""

import os
import sys
import csv
import glob
import json
import time
import threading
import datetime as dt
import traceback

# --- Harici bağımlılıklar — yoksa sistem yine çalışsın ---
try:
    import requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False

try:
    import pandas as pd
    _HAS_PANDAS = True
except Exception:
    # ImportError'dan başka hatalar da olabilir (ör. numpy/pandas ABI uyumsuzluğu
    # → ValueError: numpy.dtype size changed). Hepsini yakala, manuel CSV'ye düş.
    _HAS_PANDAS = False

# -----------------------------------------------------------------------------
# AYARLAR
# -----------------------------------------------------------------------------
OLLAMA_URL  = "http://localhost:11434/api/generate"
MODEL_NAME  = "llama3"
OLLAMA_TIMEOUT = 15  # saniye — çok beklememek için kısa tutuldu

# Çalışma kök dizini
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Çıktıların gideceği alt klasör
KAYIT_DIR_ADI = "Kayitli-Veri"

# Kaynak CSV desenleri (base_dir altında aranır)
_GPS_CSV_PATTERN_PRIMARY   = "surekli_gps_kayit_*.csv"   # eski sürekli kayıt
_GPS_CSV_PATTERN_FALLBACK  = "canli_log.csv"             # ikili.py çıktısı
_IMU_CSV_PATTERN           = "IMU_*.csv"

# Çıktı dosyaları (Kayitli-Veri/ altına yazılır)
DATASET_NAME  = "gaca_finetune_dataset.jsonl"
ANALIZ_LOG    = "gaca_analiz_log.txt"
HATA_LOG      = "gaca_ai_hata.log"

# Arka plan dataset toplama periyodu (saniye)
DATASET_PERIYOT = 10.0

# Ollama durumu — bir kez sorgulanır, sonuç cache'lenir
_ollama_uygun = None
_ollama_son_deneme = 0.0
_OLLAMA_RETRY_SURESI = 30.0  # kapalıysa 30sn'de bir tekrar dene


# -----------------------------------------------------------------------------
# KLASÖR & DOSYA YARDIMCILARI
# -----------------------------------------------------------------------------
def set_base_dir(path: str):
    """Launcher farklı dizinden çağırırsa kök yolu güncelle."""
    global _BASE_DIR
    _BASE_DIR = os.path.abspath(path)
    _ensure_kayit_dir()

def _kayit_dir() -> str:
    """Kayitli-Veri/ klasörünün tam yolu."""
    return os.path.join(_BASE_DIR, KAYIT_DIR_ADI)

def _ensure_kayit_dir() -> str:
    """Kayitli-Veri/ klasörü yoksa oluşturur, yolunu döner."""
    d = _kayit_dir()
    try:
        os.makedirs(d, exist_ok=True)
    except Exception as e:
        _log_hata(f"Kayitli-Veri klasörü oluşturulamadı: {e}")
    return d

def _kayit(filename: str) -> str:
    """Kayitli-Veri/ altında bir dosya yolu döner."""
    return os.path.join(_ensure_kayit_dir(), filename)

def _base(filename: str) -> str:
    """_BASE_DIR (scriptin yanı) altında bir dosya yolu döner."""
    return os.path.join(_BASE_DIR, filename)

def _log_hata(mesaj: str):
    """Hata log dosyasına zaman damgalı satır ekle."""
    try:
        d = _ensure_kayit_dir()
        with open(os.path.join(d, HATA_LOG), "a", encoding="utf-8") as f:
            f.write(f"[{dt.datetime.now().isoformat(timespec='seconds')}] {mesaj}\n")
    except Exception:
        pass  # loglama hatayı büyütmesin


# -----------------------------------------------------------------------------
# OLLAMA KONTROL
# -----------------------------------------------------------------------------
def ollama_hazir_mi() -> bool:
    """Ollama servisi çalışıyor mu? 30sn cache'li sağlık kontrolü."""
    global _ollama_uygun, _ollama_son_deneme
    if not _HAS_REQUESTS:
        return False
    simdi = time.time()
    # Yakın zamanda baktıysak cache'den dön
    if _ollama_uygun is True:
        return True
    if _ollama_uygun is False and (simdi - _ollama_son_deneme) < _OLLAMA_RETRY_SURESI:
        return False
    _ollama_son_deneme = simdi
    try:
        r = requests.get("http://localhost:11434/api/tags", timeout=3)
        _ollama_uygun = (r.status_code == 200)
    except Exception:
        _ollama_uygun = False
    return _ollama_uygun


# -----------------------------------------------------------------------------
# LLM ÇAĞRISI — Ollama yoksa fallback özetleyici devrede
# -----------------------------------------------------------------------------
def ask_llama(prompt: str, context_data: str, kisa: bool = True) -> str:
    """LLM'e sor. Ollama yoksa kural-tabanlı fallback ile yine özet döner."""
    if ollama_hazir_mi():
        if kisa:
            sistem = ("Sen GACA insansız kara aracının beynisin. "
                      "Verilen teknik veriyi SADECE TEK CÜMLE ile, en fazla 25 kelime, "
                      "Türkçe ve mühendislik diliyle özetle. Gereksiz giriş-açıklama yapma.")
            num_predict = 80
        else:
            sistem = ("Sen GACA insansız kara aracının beynisin. "
                      "Türkçe ve teknik bir cevap ver.")
            num_predict = 400
        payload = {
            "model":  MODEL_NAME,
            "prompt": f"Sistem: {sistem}\nVeriler: {context_data}\nTalimat: {prompt}",
            "stream": False,
            "options": {"num_predict": num_predict, "temperature": 0.3}
        }
        try:
            r = requests.post(OLLAMA_URL, json=payload, timeout=OLLAMA_TIMEOUT)
            cevap = r.json().get("response", "").strip()
            if cevap:
                return cevap
            # Boş cevap → fallback'e düş
            _log_hata("Ollama boş cevap döndü, fallback kullanılıyor")
        except Exception as e:
            _log_hata(f"Ollama çağrı hatası: {e}")
            # Ollama'yı kapalı olarak işaretle — bir sonraki çağrı hızlı fallback olsun
            global _ollama_uygun
            _ollama_uygun = False

    # --- FALLBACK: kural-tabanlı özet ---
    return _fallback_ozet(context_data, kisa)


def _fallback_ozet(context_json: str, kisa: bool) -> str:
    """Ollama yoksa bile telemetriden anlamlı bir özet üretir.
    Böylece dataset üretimi hiç durmaz."""
    try:
        d = json.loads(context_json) if isinstance(context_json, str) else context_json
    except Exception:
        d = {}

    parca = []
    # GPS durumu
    gps_n = d.get("gps_satir_sayisi", 0)
    if gps_n > 0:
        parca.append(f"GPS aktif ({gps_n} kayıt)")
        son = d.get("son_konum") or {}
        lat = son.get("latitude") or son.get("Enlem")
        lon = son.get("longitude") or son.get("Boylam")
        hdg = son.get("heading") or son.get("Yön")
        if lat is not None and lon is not None:
            try:
                parca.append(f"konum {float(lat):.5f},{float(lon):.5f}")
            except Exception:
                pass
        if hdg is not None:
            try:
                parca.append(f"yön {float(hdg):.0f}°")
            except Exception:
                pass
    else:
        parca.append("GPS kaydı henüz yok")

    # IMU
    if "son_imu" in d:
        imu_n = d.get("imu_satir_sayisi", 0)
        parca.append(f"IMU aktif ({imu_n} örnek)")

    # Rota
    rota_n = d.get("rota_waypoint_sayisi", 0)
    if rota_n > 0:
        parca.append(f"rota {rota_n} nokta")

    # Duruş tekrarı (durmuş/yavaşlamış olabilir)
    en_cok = d.get("en_cok_durulan") or []
    if en_cok and isinstance(en_cok, list):
        try:
            max_tekrar = max(int(r.get("tekrar", 0)) for r in en_cok)
            if max_tekrar > 5:
                parca.append(f"durağanlık tespit (en fazla {max_tekrar} tekrar)")
        except Exception:
            pass

    if not parca:
        parca.append("telemetri bekleniyor")

    if kisa:
        return "Araç durumu: " + ", ".join(parca) + "."
    else:
        return ("Telemetri özeti: " + ", ".join(parca) +
                ". (Ollama devre dışı — kural-tabanlı fallback ile üretildi.)")


# -----------------------------------------------------------------------------
# VERİ TOPLAYICI
# -----------------------------------------------------------------------------
def _latest(pattern: str) -> str | None:
    """_BASE_DIR altında glob pattern ile en yeni dosyayı bul."""
    hits = glob.glob(os.path.join(_BASE_DIR, pattern))
    # Kayitli-Veri içindekileri de tara (kullanıcı oraya taşıdıysa)
    hits += glob.glob(os.path.join(_kayit_dir(), pattern))
    return max(hits, key=os.path.getmtime) if hits else None


def _gps_dosyasi_bul() -> tuple[str | None, str]:
    """
    GPS kaynağını bul:
    1) Önce surekli_gps_kayit_*.csv
    2) Yoksa canli_log.csv (ikili.py'nin çıktısı)
    Döner: (yol, tip) — tip: 'surekli' | 'canli_log' | ''
    """
    f = _latest(_GPS_CSV_PATTERN_PRIMARY)
    if f and os.path.getsize(f) > 0:
        return f, "surekli"
    # canli_log.csv hem base_dir'de hem Kayitli-Veri'de olabilir
    for cand in (_base(_GPS_CSV_PATTERN_FALLBACK), _kayit(_GPS_CSV_PATTERN_FALLBACK)):
        if os.path.exists(cand) and os.path.getsize(cand) > 0:
            return cand, "canli_log"
    return None, ""


def _csv_son_satir_manuel(path: str) -> dict:
    """Pandas yoksa CSV'yi manuel oku (son satır + satır sayısı)."""
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            son = None
            n = 0
            for row in reader:
                son = row
                n += 1
            return {"_satir_sayisi": n, "_son_satir": son or {}}
    except Exception as e:
        return {"_hata": str(e), "_satir_sayisi": 0, "_son_satir": {}}


def durum_topla() -> dict:
    """Diskteki tüm kayıt dosyalarından anlık durum çıkar."""
    durum = {
        "zaman": dt.datetime.now().isoformat(timespec="seconds"),
        "base_dir": _BASE_DIR,
        "kayit_dir": _kayit_dir(),
        "ollama_hazir": ollama_hazir_mi(),
        "pandas_var": _HAS_PANDAS,
    }

    # --- GPS kaydı ---
    gps_file, gps_tipi = _gps_dosyasi_bul()
    if gps_file:
        durum["gps_dosya"] = os.path.basename(gps_file)
        durum["gps_tipi"] = gps_tipi
        try:
            if _HAS_PANDAS:
                df = pd.read_csv(gps_file)
                durum["gps_satir_sayisi"] = int(len(df))
                if len(df):
                    son = df.iloc[-1].to_dict()
                    durum["son_konum"] = {
                        k: (float(v) if isinstance(v, (int, float)) else v)
                        for k, v in son.items()
                    }
                    # Tekrar eden konum analizi — sadece Enlem/Boylam varsa
                    latlon_cols = [c for c in df.columns
                                   if c.lower() in ("enlem", "latitude", "lat")]
                    lonlon_cols = [c for c in df.columns
                                   if c.lower() in ("boylam", "longitude", "lon")]
                    if latlon_cols and lonlon_cols:
                        lat_c, lon_c = latlon_cols[0], lonlon_cols[0]
                        grp = (df.groupby([lat_c, lon_c])
                               .size().reset_index(name="tekrar"))
                        en_cok = grp.sort_values("tekrar", ascending=False).head(3)
                        durum["en_cok_durulan"] = en_cok.to_dict("records")
            else:
                # pandas yoksa manuel oku
                info = _csv_son_satir_manuel(gps_file)
                durum["gps_satir_sayisi"] = info.get("_satir_sayisi", 0)
                if info.get("_son_satir"):
                    durum["son_konum"] = info["_son_satir"]
        except Exception as e:
            durum["gps_hata"] = str(e)
            durum["gps_satir_sayisi"] = 0
    else:
        durum["gps_satir_sayisi"] = 0

    # --- IMU kaydı ---
    imu_file = _latest(_IMU_CSV_PATTERN)
    if imu_file and os.path.getsize(imu_file) > 0:
        try:
            if _HAS_PANDAS:
                df = pd.read_csv(imu_file)
                if len(df):
                    son = df.iloc[-1].to_dict()
                    durum["son_imu"] = {k: son[k] for k in list(son)[:6]}
                    durum["imu_satir_sayisi"] = int(len(df))
            else:
                info = _csv_son_satir_manuel(imu_file)
                if info.get("_son_satir"):
                    son = info["_son_satir"]
                    durum["son_imu"] = {k: son[k] for k in list(son)[:6]}
                    durum["imu_satir_sayisi"] = info.get("_satir_sayisi", 0)
        except Exception as e:
            durum["imu_hata"] = str(e)

    # --- Rota (waypoint) log ---
    for rota_path in (_base("canli_log.csv"), _kayit("canli_log.csv")):
        if os.path.exists(rota_path):
            try:
                if _HAS_PANDAS:
                    df = pd.read_csv(rota_path)
                    durum["rota_waypoint_sayisi"] = int(len(df))
                else:
                    info = _csv_son_satir_manuel(rota_path)
                    durum["rota_waypoint_sayisi"] = info.get("_satir_sayisi", 0)
                break
            except Exception:
                pass

    return durum


# -----------------------------------------------------------------------------
# FINE-TUNE DATASET YAZICI (Alpaca JSONL)
# -----------------------------------------------------------------------------
_dataset_lock = threading.Lock()


def dataset_ekle(instruction: str, input_data: str, output: str,
                 etiket: str = "canli"):
    """Dataset'e 1 eğitim örneği ekler. Dosya Kayitli-Veri/ altında."""
    kayit = {
        "instruction": instruction,
        "input":       input_data,
        "output":      output,
        "meta": {
            "tarih":  dt.datetime.now().isoformat(timespec="seconds"),
            "etiket": etiket,
            "arac":   "GACA",
            "kaynak": "ollama" if ollama_hazir_mi() else "fallback",
        },
    }
    try:
        with _dataset_lock:
            with open(_kayit(DATASET_NAME), "a", encoding="utf-8") as f:
                f.write(json.dumps(kayit, ensure_ascii=False) + "\n")
        return True
    except Exception as e:
        _log_hata(f"dataset_ekle hatası: {e}")
        return False


def dataset_satir_sayisi() -> int:
    """Mevcut dataset dosyasındaki satır sayısı."""
    path = _kayit(DATASET_NAME)
    if not os.path.exists(path):
        return 0
    try:
        with open(path, "r", encoding="utf-8") as f:
            return sum(1 for _ in f)
    except Exception:
        return 0


# -----------------------------------------------------------------------------
# ARKA PLAN ÜRETİCİSİ
# -----------------------------------------------------------------------------
class ArkaplanEgitici(threading.Thread):
    """Periyodik olarak durum snapshot'ı alır, LLM/fallback ile özetler,
    JSONL dataset'e ekler."""

    def __init__(self, periyot: float = DATASET_PERIYOT, log_fn=None):
        super().__init__(daemon=True)
        self.periyot = periyot
        self._dur = threading.Event()
        self.uretilen = 0
        self._log_fn = log_fn or (lambda msg: None)

    def stop(self):
        self._dur.set()

    def run(self):
        self._log_fn(f"[ArkaplanEgitici] başladı (periyot {self.periyot:.0f}s, "
                     f"ollama={ollama_hazir_mi()})")
        while not self._dur.is_set():
            try:
                durum = durum_topla()

                # GEVŞEK ŞART: GPS veya IMU varsa üret; hiçbir şey yoksa da
                # yine de zaman-damgalı bir "bekleme" kaydı üret ki dataset ilerlesin.
                gps_n = durum.get("gps_satir_sayisi", 0)
                imu_var = "son_imu" in durum

                ctx = json.dumps(durum, ensure_ascii=False, default=str)
                soru = "Bu telemetriye bakarak aracın şu anki durumunu tek cümlede özetle."

                if gps_n >= 1 or imu_var:
                    # Gerçek telemetri var
                    cevap = ask_llama(soru, ctx, kisa=True)
                    etiket = "otomatik_telemetri"
                else:
                    # Hiç veri yok → yine de "idle" kaydı ekle ki dataset büyüsün
                    cevap = _fallback_ozet(ctx, kisa=True)
                    etiket = "bekleme_idle"

                if cevap and dataset_ekle(soru, ctx, cevap, etiket=etiket):
                    self.uretilen += 1
                    if self.uretilen == 1 or self.uretilen % 10 == 0:
                        self._log_fn(f"[ArkaplanEgitici] {self.uretilen} örnek üretildi "
                                     f"(etiket={etiket})")
            except Exception as e:
                _log_hata(f"Arkaplan döngü hatası: {e}\n{traceback.format_exc()}")
                self._log_fn(f"[ArkaplanEgitici] HATA: {e}")
            self._dur.wait(self.periyot)


# -----------------------------------------------------------------------------
# ANLIK KISA ANALİZ
# -----------------------------------------------------------------------------
def anlik_analiz() -> str:
    durum = durum_topla()
    ctx = json.dumps(durum, ensure_ascii=False, default=str)
    soru = "Aracın şu anki durumunu tek cümlede, kısa ve teknik olarak özetle."
    cevap = ask_llama(soru, ctx, kisa=True)

    satir = f"[{durum['zaman']}] {cevap}"
    try:
        with open(_kayit(ANALIZ_LOG), "a", encoding="utf-8") as f:
            f.write(satir + "\n")
    except Exception as e:
        _log_hata(f"anliz log yazma hatası: {e}")

    dataset_ekle(soru, ctx, cevap, etiket="kullanici_sorgusu")
    return cevap


# -----------------------------------------------------------------------------
# MAIN (CLI modu)
# -----------------------------------------------------------------------------
def main():
    args = sys.argv[1:]
    _ensure_kayit_dir()

    print(f"[✓] Kayit klasörü: {_kayit_dir()}")
    print(f"[✓] Ollama hazır mı: {ollama_hazir_mi()}")
    if not ollama_hazir_mi():
        print("[!] Ollama kapalı — kural-tabanlı fallback ile dataset yine üretilecek.")
    print(f"[✓] Mevcut dataset satır sayısı: {dataset_satir_sayisi()}")

    egitici = ArkaplanEgitici(periyot=DATASET_PERIYOT, log_fn=print)
    egitici.start()
    print(f"[✓] Arka plan dataset aktif → {_kayit(DATASET_NAME)}")

    try:
        if "--tek" in args:
            print("\n[GACA ZEKASI]:", anlik_analiz())
            return

        if "--sadece-dataset" in args:
            print("Sadece dataset toplama modunda. Ctrl+C ile çık.")
            while True:
                time.sleep(5)
                print(f"  toplam örnek: {egitici.uretilen}   ", end="\r")

        # interaktif
        print("=" * 56)
        print(" GACA AI — canlı analiz + otomatik eğitim verisi")
        print(" boş Enter → anlık kısa durum analizi")
        print(" exit     → çıkış")
        print("=" * 56)
        while True:
            try:
                soru = input("\nOkbi: ").strip()
            except EOFError:
                break
            if soru.lower() == "exit":
                break
            if soru == "":
                print(f"\n[GACA ZEKASI]: {anlik_analiz()}")
                continue

            durum = durum_topla()
            ctx = json.dumps(durum, ensure_ascii=False, default=str)
            cevap = ask_llama(soru, ctx, kisa=False)
            print(f"\n[GACA ZEKASI]:\n{cevap}")
            dataset_ekle(soru, ctx, cevap, etiket="serbest_sohbet")

    finally:
        egitici.stop()
        print(f"\n[✓] Bu oturumda üretilen örnek: {egitici.uretilen}")
        print(f"[✓] Toplam dataset satırı: {dataset_satir_sayisi()}")
        print(f"[✓] Dataset: {_kayit(DATASET_NAME)}")
        print(f"[✓] Analiz log: {_kayit(ANALIZ_LOG)}")


if __name__ == "__main__":
    main()