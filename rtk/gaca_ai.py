"""
GACA AI — Canlı Analiz + Otomatik Fine-Tune Dataset Üreteci
============================================================
- palisohbet.py ile aynı LLM'i (Ollama llama3) kullanır.
- Sürekli GPS CSV + IMU CSV + son MAVLink/engel verilerini okur.
- ÇOK KISA bir durum analizi döner (tek cümle, ~25 kelime).
- ARKA PLANDA: Llama3 için fine-tune edilebilir bir JSONL dataset
  dosyasını otomatik büyütür (Alpaca formatı, Ollama/LoRA uyumlu).

Kullanım:
    python3 gaca_ai.py                   # interaktif sohbet
    python3 gaca_ai.py --tek             # tek seferlik anlık analiz
    python3 gaca_ai.py --sadece-dataset  # sadece arkada veri toplasin,
                                         # LLM'e soru sorulmasın

Çıktı dosyaları:
    gaca_finetune_dataset.jsonl   → Fine-tune için hazır veri
    gaca_analiz_log.txt           → İnsan-okur analiz geçmişi
"""

import os
import sys
import csv
import glob
import json
import time
import queue
import threading
import datetime as dt
import requests
import pandas as pd

# -----------------------------------------------------------------------------
# AYARLAR
# -----------------------------------------------------------------------------
OLLAMA_URL      = "http://localhost:11434/api/generate"
MODEL_NAME      = "llama3"

# Sürekli kayıt dosyaları (launcher.py ile aynı dizin beklenir)
GPS_CSV_GLOB    = "surekli_gps_kayit_*.csv"   # en yenisi seçilir
IMU_CSV_GLOB    = "IMU_*.csv"
ROUTE_CSV       = "canli_log.csv"             # main.py'nin kullandığı waypoint log

# Fine-tune dataset dosyası (her çalıştırmada append'lenir)
DATASET_PATH    = "gaca_finetune_dataset.jsonl"
ANALIZ_LOG      = "gaca_analiz_log.txt"

# Arka plan dataset toplama periyodu (saniye)
DATASET_PERIYOT = 10.0


# -----------------------------------------------------------------------------
# LLM ÇAĞRISI (palisohbet.py ile aynı mantık, ama kısa cevap kısıtı eklendi)
# -----------------------------------------------------------------------------
def ask_llama(prompt: str, context_data: str, kisa: bool = True) -> str:
    """Ollama llama3'e soru sor. kisa=True ise tek cümlelik özet ister."""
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
        r = requests.post(OLLAMA_URL, json=payload, timeout=30)
        return r.json().get("response", "").strip()
    except Exception as e:
        return f"[Ollama hata] {e}"


# -----------------------------------------------------------------------------
# VERİ TOPLAYICI — tüm CSV'leri okur, anlık durum sözlüğü üretir
# -----------------------------------------------------------------------------
def _latest(pattern: str) -> str | None:
    hits = glob.glob(pattern)
    return max(hits, key=os.path.getmtime) if hits else None


def durum_topla() -> dict:
    """Diskteki tüm kayıt dosyalarından anlık durum çıkar."""
    durum = {"zaman": dt.datetime.now().isoformat(timespec="seconds")}

    # --- Sürekli GPS kaydı ---
    gps_file = _latest(GPS_CSV_GLOB)
    if gps_file and os.path.getsize(gps_file) > 0:
        try:
            df = pd.read_csv(gps_file)
            durum["gps_dosya"] = os.path.basename(gps_file)
            durum["gps_satir_sayisi"] = int(len(df))
            if len(df):
                son = df.iloc[-1].to_dict()
                durum["son_konum"] = {k: (float(v) if isinstance(v, (int, float)) else v)
                                      for k, v in son.items()}

                # Tekrar eden konumlar = araç durmuş/yavaşlamış olabilir
                if {"Enlem", "Boylam"}.issubset(df.columns):
                    grp = (df.groupby(["Enlem", "Boylam"])
                             .size().reset_index(name="tekrar"))
                    en_cok = grp.sort_values("tekrar", ascending=False).head(3)
                    durum["en_cok_durulan"] = en_cok.to_dict("records")
        except Exception as e:
            durum["gps_hata"] = str(e)

    # --- IMU kaydı ---
    imu_file = _latest(IMU_CSV_GLOB)
    if imu_file and os.path.getsize(imu_file) > 0:
        try:
            df = pd.read_csv(imu_file)
            if len(df):
                son = df.iloc[-1].to_dict()
                durum["son_imu"] = {k: son[k] for k in list(son)[:6]}  # ilk 6 kolon
                durum["imu_satir_sayisi"] = int(len(df))
        except Exception as e:
            durum["imu_hata"] = str(e)

    # --- Rota (waypoint) log ---
    if os.path.exists(ROUTE_CSV):
        try:
            df = pd.read_csv(ROUTE_CSV)
            durum["rota_waypoint_sayisi"] = int(len(df))
        except Exception:
            pass

    return durum


# -----------------------------------------------------------------------------
# FINE-TUNE DATASET YAZICI
# Alpaca / Ollama uyumlu JSONL: {"instruction","input","output"}
# -----------------------------------------------------------------------------
_dataset_lock = threading.Lock()


def dataset_ekle(instruction: str, input_data: str, output: str,
                 etiket: str = "canli"):
    """Her satır = 1 eğitim örneği. JSONL formatı Ollama ve LoRA ile uyumlu."""
    kayit = {
        "instruction": instruction,
        "input":       input_data,
        "output":      output,
        "meta": {
            "tarih":  dt.datetime.now().isoformat(timespec="seconds"),
            "etiket": etiket,
            "arac":   "GACA",
        },
    }
    with _dataset_lock:
        with open(DATASET_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(kayit, ensure_ascii=False) + "\n")


# -----------------------------------------------------------------------------
# ARKA PLAN GÖREVİ — periyodik olarak durumu yakalayıp eğitim verisi üretir
# -----------------------------------------------------------------------------
class ArkaplanEgitici(threading.Thread):
    """Belirli aralıklarla durum snapshot'ı alır, LLM ile etiketler,
    JSONL dataset'e ekler. Böylece model kendi telemetrisiyle eğitilir."""

    def __init__(self, periyot: float = DATASET_PERIYOT):
        super().__init__(daemon=True)
        self.periyot = periyot
        self._dur = threading.Event()
        self.uretilen = 0

    def stop(self):
        self._dur.set()

    def run(self):
        while not self._dur.is_set():
            try:
                durum = durum_topla()

                # Çok az veri varsa atla
                if durum.get("gps_satir_sayisi", 0) < 2 and "son_imu" not in durum:
                    self._dur.wait(self.periyot)
                    continue

                ctx = json.dumps(durum, ensure_ascii=False)
                soru = "Bu telemetriye bakarak aracın şu anki durumunu tek cümlede özetle."
                cevap = ask_llama(soru, ctx, kisa=True)

                if cevap and "hata" not in cevap.lower():
                    dataset_ekle(
                        instruction=soru,
                        input_data=ctx,
                        output=cevap,
                        etiket="otomatik_telemetri",
                    )
                    self.uretilen += 1
            except Exception as e:
                print(f"[arkaplan hata] {e}", file=sys.stderr)
            self._dur.wait(self.periyot)


# -----------------------------------------------------------------------------
# ANLIK KISA ANALİZ (kullanıcı tetikler)
# -----------------------------------------------------------------------------
def anlik_analiz() -> str:
    durum = durum_topla()
    ctx = json.dumps(durum, ensure_ascii=False)
    soru = "Aracın şu anki durumunu tek cümlede, kısa ve teknik olarak özetle."
    cevap = ask_llama(soru, ctx, kisa=True)

    # Hem ekrana hem loga yaz
    satir = f"[{durum['zaman']}] {cevap}"
    with open(ANALIZ_LOG, "a", encoding="utf-8") as f:
        f.write(satir + "\n")

    # Bu anı da eğitim verisine ekle (kullanıcı-tetiklediği örnek)
    dataset_ekle(soru, ctx, cevap, etiket="kullanici_sorgusu")
    return cevap


# -----------------------------------------------------------------------------
# MAIN
# -----------------------------------------------------------------------------
def main():
    args = sys.argv[1:]

    # Arka plan dataset üreticiyi her durumda başlat
    egitici = ArkaplanEgitici(periyot=DATASET_PERIYOT)
    egitici.start()
    print(f"[✓] Arka plan eğitim dataset'i aktif → {DATASET_PATH} "
          f"(her {DATASET_PERIYOT:.0f}sn bir örnek)")

    try:
        if "--tek" in args:
            print("\n[GACA ZEKASI]:", anlik_analiz())
            return

        if "--sadece-dataset" in args:
            print("Sadece dataset toplama modunda. Ctrl+C ile çık.")
            while True:
                time.sleep(5)
                print(f"  toplam örnek: {egitici.uretilen}", end="\r")
            return

        # interaktif sohbet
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
            ctx = json.dumps(durum, ensure_ascii=False)
            cevap = ask_llama(soru, ctx, kisa=False)
            print(f"\n[GACA ZEKASI]:\n{cevap}")
            # kullanıcıyla olan serbest sohbeti de eğitim verisine kat
            dataset_ekle(soru, ctx, cevap, etiket="serbest_sohbet")

    finally:
        egitici.stop()
        print(f"\n[✓] Toplam otomatik üretilen eğitim örneği: {egitici.uretilen}")
        print(f"[✓] Dataset dosyası: {DATASET_PATH}")
        print(f"[✓] Analiz log:     {ANALIZ_LOG}")


if __name__ == "__main__":
    main()