# GACA Araç Kontrol Sistemi — Teknik Dokümantasyon

## 📋 İçindekiler
1. [Sistem Mimarisi](#sistem-mimarisi)
2. [Kütüphane Yapısı](#kütüphane-yapısı)
3. [Launcher Arayüzü — Kod Detayları](#launcher-arayüzü)
4. [Thread Yapısı ve Asenkron İşlemler](#thread-yapısı)
5. [Veri Akışı](#veri-akışı)
6. [AI Modülü Entegrasyonu](#ai-modülü)
7. [Kullanım Kılavuzu](#kullanım-kılavuzu)
8. [Sorun Giderme](#sorun-giderme)

---

## 🏗 Sistem Mimarisi

### Dosya Yapısı
```
rtk/
├── launcher.py          # Ana GUI kontrol paneli (1864 satır, PyQt5)
├── gaca_ai.py           # LLM entegrasyonu + dataset üretici (307 satır)
├── main.py              # Otonom sürüş (waypoint takip + MAVLink)
├── ikili.py             # GPS kayıt + GPKG dönüştürücü (QGIS)
├── zed_record.py        # ZED kamera video kaydı
├── engel.py             # ZED depth + engel tespiti
├── palisohbet.py        # Basit LLM sohbet (eski versiyon)
├── kurulum.sh           # Otomatik kurulum scripti
├── requirements.txt     # Python bağımlılıkları
└── gaca_env/            # Python sanal ortamı (venv)
```

### Mimari Katmanlar
```
┌─────────────────────────────────────────────┐
│         LAUNCHER.PY (GUI Katmanı)           │
│    PyQt5 Event Loop + 3-Sütun Layout        │
└──────────────┬──────────────────────────────┘
               │
    ┌──────────┴──────────┬──────────────┬─────────────┐
    │                     │              │             │
┌───▼────┐  ┌────────▼────────┐  ┌──────▼─────┐  ┌───▼─────┐
│MAVLink │  │ TCP Socket      │  │ UDP Streams│  │ AI/LLM  │
│Thread  │  │ (Araç Komutu)   │  │ (ZED/Engel)│  │ Thread  │
└───┬────┘  └────────┬────────┘  └──────┬─────┘  └───┬─────┘
    │                │                  │            │
┌───▼────────────────▼──────────────────▼────────────▼─────┐
│         DONANIM + YAZILIM KATMANI                         │
│  • GPS/RTK (MAVLink)    • ZED Kamera (pyzed)              │
│  • Lidar (RPLidar)      • Arduino (TCP Socket)            │
│  • Ollama (llama3)      • Dosya I/O (CSV/JSONL)           │
└───────────────────────────────────────────────────────────┘
```

---

## 📚 Kütüphane Yapısı

### Ana Bağımlılıklar

#### 1. **PyQt5** — GUI Framework
```python
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QFrame, QLabel, QPushButton, QComboBox,
    QTextEdit, QSizePolicy, QDoubleSpinBox, QLineEdit
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer, QPointF
from PyQt5.QtGui import (
    QFont, QPainter, QPen, QColor, QPolygonF, QBrush, 
    QPixmap, QPainterPath
)
```
**Rol:** 
- Event-driven GUI (main loop: `app.exec_()`)
- Thread desteği (`QThread` → UI donması engellenir)
- Signal/Slot pattern (thread'ler arası güvenli iletişim)

**Kritik Noktalar:**
- `QThread` ile ağır işlemler (Ollama çağrıları, MAVLink okuma) UI thread'inden ayrılmış
- `pyqtSignal` ile thread → GUI iletişimi (thread-safe)

---

#### 2. **pymavlink** — MAVLink Protokolü
```python
from pymavlink import mavutil

# Bağlantı (GPS/RTK modülü)
mav = mavutil.mavlink_connection("/dev/ttyACM0", baud=57600)

# Veri okuma (blocking)
msg = mav.recv_match(type='GLOBAL_POSITION_INT', blocking=True)
lat = msg.lat / 1e7  # Mikro-derece → derece
lon = msg.lon / 1e7
heading = msg.hdg / 100  # Centi-derece → derece
```
**Kullanım Yerleri:**
- `launcher.py` → `MavThread` (GPS verilerini sürekli oku)
- `main.py` → Waypoint navigasyonu
- `ikili.py` → GPS kayıt + GPKG

**Thread Yapısı:**
```python
class MavThread(QThread):
    gps = pyqtSignal(dict)  # {lat, lon, alt, hdg, fix, ...}
    
    def run(self):
        while self._run:
            msg = self.mav.recv_match(...)  # Blocking okuma
            if msg:
                self.gps.emit(parsed_data)  # GUI'ye gönder
```

---

#### 3. **OpenCV (cv2)** — Görüntü İşleme
```python
import cv2
import numpy as np

# ZED kamera (engel.py)
cv_image = image_sl.get_data()  # ZED → NumPy array
cv_depth = depth_map_sl.get_data()  # Derinlik haritası

# ROI (Region of Interest) kesme
roi_depth = cv_depth[y:y+h, x:x+w]
distance = roi_depth[y_point, x_point]  # Piksel bazlı mesafe

# Görselleştirme
cv2.circle(image, (x, y), radius, color, -1)
cv2.putText(image, text, (x, y), font, size, color, thickness)
```
**Kullanım Yerleri:**
- `zed_record.py` → Video kaydı (`VideoWriter`)
- `engel.py` → Depth map + engel tespiti
- `launcher.py` → UDP stream decode (JPEG → numpy array)

---

#### 4. **pyzed (ZED SDK)** — Stereo Kamera
```python
import pyzed.sl as sl

zed = sl.Camera()
init_params = sl.InitParameters()
init_params.camera_resolution = sl.RESOLUTION.HD720
init_params.depth_mode = sl.DEPTH_MODE.NEURAL
init_params.set_from_serial_number(14913510)  # Kamera SN

zed.open(init_params)

# Frame yakalama
image_zed = sl.Mat()
depth_map = sl.Mat()

if zed.grab() == sl.ERROR_CODE.SUCCESS:
    zed.retrieve_image(image_zed, sl.VIEW.LEFT)
    zed.retrieve_measure(depth_map, sl.MEASURE.DEPTH)
```
**Kullanım Yerleri:**
- `zed_record.py` → HD720 video kaydı
- `engel.py` → NEURAL depth mode ile engel mesafesi
- `launcher.py` → ZedThread (webcam fallback varsa)

---

#### 5. **socket** — TCP/UDP İletişim
```python
import socket

# TCP (araç kumanda - main.py)
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.connect(("192.168.1.126", 12345))
sock.send(f"SN{steering}\n".encode())  # Direksiyon komutu

# UDP (engel → launcher video stream)
udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
udp_sock.sendto(jpeg_data, ("127.0.0.1", 12346))
```
**Thread-Safe Okuma (launcher.py):**
```python
class UdpThread(QThread):
    frame = pyqtSignal(bytes)  # JPEG bayt dizisi
    
    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("0.0.0.0", port))
        while self._run:
            data, _ = sock.recvfrom(65535)  # Blocking
            self.frame.emit(data)
```

---

#### 6. **requests** — Ollama API
```python
import requests

url = "http://localhost:11434/api/generate"
payload = {
    "model": "llama3",
    "prompt": "...",
    "stream": False,
    "options": {"num_predict": 80, "temperature": 0.3}
}
response = requests.post(url, json=payload, timeout=30)
cevap = response.json()["response"]
```
**Thread Yapısı (launcher.py):**
```python
class AIAskThread(QThread):
    cevap = pyqtSignal(str)
    hata = pyqtSignal(str)
    
    def run(self):
        # 10-20sn sürebilir → UI thread'de yapılmaz!
        cevap = gaca_ai.ask_llama(soru, ctx, kisa=True)
        self.cevap.emit(cevap)
```

---

#### 7. **QGIS (ikili.py)** — GeoPackage Dönüştürme
```python
from qgis.core import (
    QgsApplication, QgsVectorLayer, QgsFields, QgsField,
    QgsPointXY, QgsGeometry, QgsFeature,
    QgsCoordinateReferenceSystem, QgsVectorFileWriter,
    QgsWkbTypes, QgsCoordinateTransformContext
)

# QGIS başlat (headless)
qgs = QgsApplication([], False)
qgs.initQgis()

# CSV → GPKG
writer = QgsVectorFileWriter.create(
    gpkg_path, fields, QgsWkbTypes.Point,
    crs, transform_context, options
)
for row in csv_data:
    point = QgsPointXY(lon, lat)
    feature = QgsFeature()
    feature.setGeometry(QgsGeometry.fromPointXY(point))
    writer.addFeature(feature)
```

---

## 🖥 Launcher Arayüzü — Kod Detayları

### Layout Yapısı (3-Sütun Grid)
```python
def _build(self):
    root = QHBoxLayout(self)
    
    # ══ SOL SÜTUN (3 birim genişlik) ══
    L = QVBoxLayout()
    root.addLayout(L, 3)
    # • GPS/TCP bağlantı
    # • Mod butonları (Kayıt/Otonom/ZED)
    # • Lidar radar görselleştirme
    # • Sistem/Feedback log pencereleri
    
    # ══ ORTA SÜTUN (3 birim) ══
    M = QVBoxLayout()
    root.addLayout(M, 3)
    # • GPS metrikleri (Card widget'ları)
    # • Pusula (IMU pitch/roll)
    # • Engel analizi kontrolü
    
    # ══ SAĞ SÜTUN (4 birim) ══
    R = QVBoxLayout()
    root.addLayout(R, 4)
    # • Canlı grafikler (Chart widget'ları)
    # • AI Co-Pilot paneli (LLM)
    # • IMU tablosu
```

### Özel Widget'lar

#### 1. **Card** — Metrik Gösterge
```python
class Card(QWidget):
    def __init__(self, label, fs=14):
        self._val = QLabel("—")
        self._val.setStyleSheet(f"font-size:{fs}px; color:{T.TEXT};")
        
    def set(self, v, color=None):
        self._val.setText(str(v))
        if color: self._val.setStyleSheet(f"color:{color};")
```
**Kullanım:** Enlem, Boylam, Rakım, Uydu Sayısı, Fix Tipi göstergeleri

---

#### 2. **Chart** — Canlı Grafik (QPainter)
```python
class Chart(QWidget):
    def __init__(self, title, unit="", color=T.BLUE):
        self._d = deque(maxlen=100)  # Son 100 veri
        
    def push(self, v):
        self._d.append(v)
        self.update()  # paintEvent tetikle
        
    def paintEvent(self, _):
        p = QPainter(self)
        # Min/max ölçekleme
        mn, mx = min(self._d), max(self._d)
        rng = mx - mn if mx != mn else 1
        
        # Çizgi çizimi
        for i in range(len(self._d) - 1):
            y1 = H - ((self._d[i] - mn) / rng) * (H - PAD*2)
            y2 = H - ((self._d[i+1] - mn) / rng) * (H - PAD*2)
            p.drawLine(x1, y1, x2, y2)
```
**Özellikler:** Auto-scaling, deque (FIFO), QPainter ile özel render

---

#### 3. **Compass** — Pusula (IMU Pitch/Roll)
```python
class Compass(QWidget):
    def __init__(self):
        self._pitch = 0.0
        self._roll = 0.0
        
    def set(self, pitch, roll):
        self._pitch = max(-90, min(90, pitch))
        self._roll = max(-90, min(90, roll))
        self.update()
        
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        
        # Horizon line (pitch'e göre kayar)
        horizon_y = cy + (self._pitch / 90) * (S / 3)
        
        # Uçak simgesi (roll'e göre döner)
        p.save()
        p.translate(cx, cy)
        p.rotate(self._roll)
        # ... wings çizimi ...
        p.restore()
```

---

#### 4. **LidarView** — 2D Lidar Radar
```python
class LidarView(QWidget):
    obstacle_changed = pyqtSignal(bool)  # Engel var/yok
    
    def __init__(self):
        self._pts = []  # [(distance, angle, z), ...]
        self._zed_dist = None  # ZED engel mesafesi
        
    def update_points(self, pts: list):
        self._pts = pts
        # Engel kontrolü (0.5-3m arası)
        obstacles = [p for p in pts if 0.5 < p[0] < 3.0]
        self.obstacle_changed.emit(len(obstacles) > 0)
        self.update()
        
    def paintEvent(self, _):
        # Polar → Cartesian dönüşüm
        for dist, angle, z in self._pts:
            rad = math.radians(angle)
            x = cx + dist * 30 * math.sin(rad)
            y = cy - dist * 30 * math.cos(rad)
            
            # Renk (mesafeye göre)
            color = self._z_to_color(z, z_min, z_max)
            p.setBrush(QBrush(color))
            p.drawEllipse(QPointF(x, y), 3, 3)
```

---

### Thread Yönetimi

#### Thread Sınıfları
```python
# 1. GPS Okuma
class MavThread(QThread):
    gps = pyqtSignal(dict)
    def run(self):
        while self._run:
            msg = mav.recv_match(blocking=True, timeout=1)
            if msg: self.gps.emit(parsed_data)

# 2. TCP Araç Bağlantısı
class TcpThread(QThread):
    ok = pyqtSignal(bool, str)
    def run(self):
        try:
            sock.connect((ip, port))
            self.ok.emit(True, "Bağlı")
        except:
            self.ok.emit(False, "Hata")

# 3. UDP Video Stream
class UdpThread(QThread):
    frame = pyqtSignal(bytes)
    def run(self):
        while self._run:
            data, _ = sock.recvfrom(65535)
            self.frame.emit(data)

# 4. Lidar Okuma
class LidarThread(QThread):
    points = pyqtSignal(list)  # [(dist, angle, z), ...]
    def run(self):
        lidar = RPLidar("/dev/ttyUSB0")
        for scan in lidar.iter_scans():
            pts = [(d/1000, a, 0) for _, a, d in scan]
            self.points.emit(pts)

# 5. ZED Kamera (Fallback Webcam)
class ZedThread(QThread):
    frame = pyqtSignal(bytes)
    def run(self):
        # ZED SDK varsa → sl.Camera
        # Yoksa → cv2.VideoCapture(0)
        while self._run:
            ret, frame = cap.read()
            _, jpg = cv2.imencode('.jpg', frame)
            self.frame.emit(jpg.tobytes())

# 6. Proses Çalıştırıcı (main.py, ikili.py, zed_record.py)
class ProcThread(QThread):
    out = pyqtSignal(str, str)  # (mesaj, renk)
    done = pyqtSignal()
    def run(self):
        proc = subprocess.Popen([sys.executable, script], ...)
        for line in proc.stdout:
            self.out.emit(line, color)
        self.done.emit()

# 7. AI Soru Thread (10-20sn sürebilir → UI donmasın)
class AIAskThread(QThread):
    cevap = pyqtSignal(str)
    hata = pyqtSignal(str)
    def run(self):
        cevap = gaca_ai.ask_llama(soru, ctx, kisa=True)
        self.cevap.emit(cevap)

# 8. AI Arka Plan Dataset Üretici
class BackgroundDatasetThread(QThread):
    tick = pyqtSignal(int)  # toplam örnek sayısı
    def run(self):
        while self._run:
            time.sleep(15)  # 15sn periyot
            durum = gaca_ai.durum_topla()
            cevap = gaca_ai.ask_llama(...)
            gaca_ai.dataset_ekle(...)
            self._uretilen += 1
            self.tick.emit(self._uretilen)
```

#### Signal-Slot Bağlantıları
```python
# GPS thread → GUI metrik güncellemeleri
self._mav_t.gps.connect(self._on_gps_data)

def _on_gps_data(self, d):
    self.lat_card.set(f"{d['lat']:.7f}")
    self.lon_card.set(f"{d['lon']:.7f}")
    self.ch_alt.push(d['alt'])  # Grafik güncelle
    # ... 15+ widget güncelleme ...

# AI thread → log penceresi
self._ai_thread.cevap.connect(self._ai_on_reply)
self._ai_thread.hata.connect(
    lambda e: self.ai_log.log(f"❌ {e}", T.RED)
)
```

---

## 🔄 Veri Akışı

### GPS → Araç Kontrolü Flow
```
┌──────────────┐
│ GPS/RTK      │ MAVLink @ 57600 baud
│ /dev/ttyACM0 │
└──────┬───────┘
       │ GLOBAL_POSITION_INT
       ▼
┌──────────────┐
│ MavThread    │ PyQt QThread
│ (launcher)   │ recv_match(blocking=True)
└──────┬───────┘
       │ pyqtSignal(dict)
       ▼
┌──────────────┐
│ _on_gps_data │ GUI slot
│ (main thread)│ → Card.set(), Chart.push()
└──────────────┘
```

### Otonom Sürüş Flow (main.py)
```
┌──────────────┐
│ canli_log.csv│ Waypoint listesi (lat, lon, heading)
└──────┬───────┘
       │ read_waypoints()
       ▼
┌──────────────────────────────────────────┐
│ main.py Ana Döngü                        │
│  while idx < len(waypoints):             │
│    1. MAVLink'ten konum al               │
│    2. Hedef waypoint seç (lookahead=5)   │
│    3. Haversine mesafe hesapla           │
│    4. calculate_steering_smooth()        │
│       → Bearing hesapla                  │
│       → Heading farkı (diff)             │
│       → Direksiyon açısı (0-200)         │
│    5. TCP socket ile araç komut et       │
│       → f"SN{steering}\n"                │
│    6. Mesafe < 1.5m → idx++              │
└──────────────────────────────────────────┘
       │ cv2.imshow() → Harita görselleştirme
       ▼
┌──────────────┐
│ TCP Socket   │ 192.168.1.126:12345
│ → Arduino    │ Direksiyon servo kontrolü
└──────────────┘
```

### Engel Tespiti Flow (engel.py)
```
┌──────────────┐
│ ZED Kamera   │ SN: 14913510, HD720, NEURAL depth
│ #14913510    │
└──────┬───────┘
       │ zed.grab()
       ▼
┌──────────────────────────────────────┐
│ retrieve_image() → cv_image          │
│ retrieve_measure(DEPTH) → cv_depth   │
└──────┬───────────────────────────────┘
       │ ROI kesme [x:500, y:150, w:1280]
       ▼
┌──────────────────────────────────────┐
│ for i in range(400, w-400, 40):      │
│   distance = roi_depth[y_point, i]   │
│   if distance < ENGEL_MESAFE*0.625:  │
│     color = RED (tehlike)            │
│   elif distance < ENGEL_MESAFE:      │
│     color = YELLOW (uyarı)           │
│   else:                              │
│     color = GREEN (güvenli)          │
└──────┬───────────────────────────────┘
       │ min_dist (en yakın engel)
       ▼
┌──────────────────────────────────────┐
│ UDP → launcher (127.0.0.1:12346)     │ JPEG stream
│ UDP → launcher (127.0.0.1:12347)     │ mesafe değeri
└──────────────────────────────────────┘
       ▼
┌──────────────┐
│ launcher     │ UdpThread.frame.emit(data)
│ LidarView    │ → update_zed_obstacle(dist)
└──────────────┘
```

### AI Veri Akışı (gaca_ai.py)
```
┌──────────────────────────────────────────┐
│ durum_topla()                            │
│  • GPS: surekli_gps_kayit_*.csv          │
│  • IMU: IMU_*.csv                        │
│  • Rota: canli_log.csv                   │
│  → JSON snapshot                         │
└──────┬───────────────────────────────────┘
       │
┌──────▼───────────────────────────────────┐
│ AIAskThread (launcher)                   │
│  soru = "araç ne durumda?"               │
│  ctx = durum_topla() → JSON              │
└──────┬───────────────────────────────────┘
       │
┌──────▼───────────────────────────────────┐
│ ask_llama(soru, ctx, kisa=True)          │
│  POST http://localhost:11434/api/generate│
│  {                                        │
│    "model": "llama3",                    │
│    "prompt": "Sistem: ... Veriler: ...", │
│    "options": {"num_predict": 80}        │
│  }                                        │
└──────┬───────────────────────────────────┘
       │ 10-20 saniye
┌──────▼───────────────────────────────────┐
│ response.json()["response"]              │
│ → "Araç 41.0151,28.9795'te durağan..."  │
└──────┬───────────────────────────────────┘
       │
┌──────▼───────────────────────────────────┐
│ dataset_ekle()                           │
│  gaca_finetune_dataset.jsonl             │
│  {                                        │
│    "instruction": "...",                 │
│    "input": "{...JSON...}",              │
│    "output": "Araç durağan...",          │
│    "meta": {"tarih", "etiket", "arac"}   │
│  }                                        │
└──────┬───────────────────────────────────┘
       │ append mode (dosya büyür)
       ▼
┌──────────────┐
│ Fine-Tune    │ Ollama Modelfile veya LoRA
│ Pipeline     │
└──────────────┘
```

---

## 🤖 AI Modülü Entegrasyonu

### Launcher'da AI Paneli Kod Yapısı
```python
# _build() içinde (sağ sütun)
ai_hdr = QHBoxLayout()
ai_hdr.addWidget(sec_label("AI CO-PILOT AĞI (LLM)"))
self.ai_dataset_lbl = QLabel("dataset: 0")
ai_hdr.addWidget(self.ai_dataset_lbl)

self.ai_log = LogBox(0)  # Esnek yükseklik
self.ai_input = QLineEdit()
self.ai_input.returnPressed.connect(self._ai_ask)

self.ai_ask_btn = CtrlBtn("Sor", T.PURPLE, 28)
self.ai_ask_btn.clicked.connect(self._ai_ask)

self.ai_quick_btn = CtrlBtn("Kısa Durum", T.BLUE, 28)
self.ai_quick_btn.clicked.connect(self._ai_quick)

# Arka plan dataset thread'i otomatik başlat
self._ai_bg = BackgroundDatasetThread(periyot=15.0)
self._ai_bg.tick.connect(
    lambda n: self.ai_dataset_lbl.setText(f"dataset: {n}")
)
self._ai_bg.start()
```

### AI Thread Handler'lar
```python
def _ai_ask(self):
    """Kullanıcı sorusu → uzun cevap"""
    soru = self.ai_input.text().strip()
    if not soru: return
    
    self.ai_log.log(f"► {soru}", T.TEXT)
    self.ai_log.log("⏱ LLM düşünüyor...", T.MUTED)
    self._ai_busy(True)  # Input/buton disable
    
    self._ai_thread = AIAskThread(soru, kisa=False)
    self._ai_thread.cevap.connect(self._ai_on_reply)
    self._ai_thread.hata.connect(
        lambda e: self.ai_log.log(f"❌ {e}", T.RED)
    )
    self._ai_thread.finished.connect(
        lambda: self._ai_busy(False)
    )
    self._ai_thread.start()

def _ai_quick(self):
    """Kısa durum analizi → tek cümle"""
    self.ai_log.log("► Kısa Durum Analizi", T.TEAL)
    self._ai_thread = AIAskThread(
        "Aracın şu anki durumunu tek cümlede özetle.",
        kisa=True
    )
    # ... aynı bağlantılar ...
    self._ai_thread.start()

def _ai_on_reply(self, cevap: str):
    self.ai_log.log(f"◆ {cevap}", T.PURPLE)
```

### gaca_ai.py — Dependency'siz CSV Okuma
```python
def durum_topla() -> dict:
    durum = {"zaman": dt.datetime.now().isoformat()}
    
    # GPS CSV (pandas yerine saf csv modülü)
    gps_file = _latest("surekli_gps_kayit_*.csv")
    if gps_file:
        with open(gps_file, 'r') as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        
        durum["gps_satir_sayisi"] = len(rows)
        durum["son_konum"] = rows[-1]
        
        # En çok durulan yerler
        konum_sayac = {}
        for row in rows:
            key = (row["Enlem"], row["Boylam"])
            konum_sayac[key] = konum_sayac.get(key, 0) + 1
        
        sirali = sorted(konum_sayac.items(), 
                        key=lambda x: x[1], reverse=True)[:3]
        durum["en_cok_durulan"] = [
            {"Enlem": float(k[0]), "Boylam": float(k[1]), 
             "tekrar": v}
            for k, v in sirali
        ]
    
    return durum
```

**Kritik Değişiklik:** Pandas bağımlılığı kaldırıldı → `numpy.dtype` hatası çözüldü.

---

## 🚀 Kullanım Kılavuzu

### 1. Kurulum (Tek Komut)
```bash
cd ~/Desktop/kod-ama-guzel-kod/rtk
chmod +x kurulum.sh
./kurulum.sh
```

Kurulum script'i:
- ✅ Sistem paketlerini kurar (apt)
- ✅ Python sanal ortamı oluşturur (`gaca_env/`)
- ✅ `--system-site-packages` ile QGIS/OpenCV erişimi sağlar
- ✅ Pip paketlerini sanal ortama kurar
- ✅ İsteğe bağlı: QGIS, Ollama, llama3

### 2. Çalıştırma
```bash
# Sanal ortamı aktif et
source gaca_env/bin/activate

# Ollama'yı başlat (AI için)
ollama serve &

# Launcher'ı aç
python3 launcher.py
```

### 3. GPS Bağlantısı
1. GPS/RTK modülünü USB'ye tak
2. Launcher → Sol sütun → **"Bul"** butonuna bas
3. Port otomatik algılanır (`/dev/ttyACM0`)
4. Yeşil nokta yanınca hazır

### 4. TCP Araç Bağlantısı
1. Arduino IP'sini gir (örn: `192.168.1.126`)
2. Port: `12345`
3. **"Bağlan"** butonuna bas
4. Mavi nokta yanınca hazır

### 5. Mod Seçimi

#### A. KAYIT MODU (`ikili.py`)
- GPS verilerini `canli_log.csv` dosyasına yazar
- Ctrl+C ile durdur → otomatik GPKG oluşturur
- QGIS'te açılabilir waypoint katmanı

#### B. OTONOM SÜRÜŞ (`main.py`)
- `canli_log.csv` dosyasındaki waypoint'leri takip eder
- TCP ile araç kumanda eder (direksiyon)
- Harita üzerinde canlı pozisyon gösterir

#### C. ZED VİDEO (`zed_record.py`)
- HD720 @ 30fps video kaydı
- `ZED_KAYIT_YYYYMMDD_HHMMSS.avi` dosyası oluşturur
- Launcher'da canlı önizleme (UDP stream)

### 6. Engel Analizi
1. Orta sütun → **"▶ Engel Analizi"** butonuna bas
2. `engel.py` ayrı pencerede başlar
3. ZED depth map + mesafe göstergeleri
4. Launcher → LidarView'de ZED verileri görünür

### 7. AI Kullanımı
#### Kısa Durum:
- Sağ sütun → **"Kısa Durum"** butonu
- Tek cümle analiz (~5-10sn)

#### Serbest Soru:
- Input kutusuna yaz: `araç nerede duraksadı?`
- Enter veya **"Sor"** butonu
- Paragraf halinde cevap (~15-20sn)

#### Dataset:
- `dataset: N` sayacı → otomatik büyür (her 15sn)
- `gaca_finetune_dataset.jsonl` dosyası oluşur
- Alpaca formatı (Ollama/LoRA uyumlu)

---

## 🔧 Sorun Giderme

### GPS Bağlanamıyor
```bash
# Port'u kontrol et
ls -l /dev/ttyACM* /dev/ttyUSB*

# İzin ver
sudo chmod 666 /dev/ttyACM0

# pymavlink test
python3 -c "
from pymavlink import mavutil
mav = mavutil.mavlink_connection('/dev/ttyACM0', baud=57600)
print(mav.recv_match(blocking=True, timeout=5))
"
```

### Ollama Bağlanamıyor
```bash
# Servis durumu
curl http://localhost:11434/api/tags

# Kapalıysa başlat
ollama serve &

# Model kontrol
ollama list
```

### ZED Kamera Algılanmıyor
```bash
# ZED SDK kurulu mu?
dpkg -l | grep zed

# Serial number kontrol (engel.py içinde)
init_params.set_from_serial_number(14913510)  # Senin SN

# Test
python3 -c "
import pyzed.sl as sl
zed = sl.Camera()
print(zed.open(sl.InitParameters()))
"
```

### AI Paneli Çalışmıyor
```bash
# gaca_ai import test
cd ~/Desktop/kod-ama-guzel-kod/rtk
source gaca_env/bin/activate
python3 -c "import gaca_ai; print('OK')"

# Dosya varlığı
ls -la | grep -E "(gaca_ai|launcher)"

# Pandas hatası yoksa OK (artık pandas yok)
```

### Thread Donması
- Ollama ilk sorguda model yükler (~5-10sn)
- Sonraki sorgular daha hızlı (~3-5sn)
- GPU yoksa CPU'da yavaş ama çalışır

---

## 📊 Performans Notları

### CPU/Bellek Kullanımı
```
launcher.py        : ~150 MB RAM
├─ MavThread       : ~5 MB
├─ ZedThread       : ~50 MB (webcam) / ~200 MB (ZED SDK)
├─ LidarThread     : ~10 MB
├─ AIAskThread     : ~100 MB (Ollama çağrısı sırasında)
└─ Background AI   : ~20 MB

engel.py (ZED)     : ~400 MB RAM, %15 CPU
main.py (otonom)   : ~80 MB RAM, %5 CPU
```

### Thread Sayısı (launcher çalışırken)
```
Main GUI Thread          : 1
MavThread                : 1
TcpThread                : 1
UdpThread (x2)           : 2 (ZED stream + mesafe)
LidarThread              : 1
ZedThread                : 1
BackgroundDatasetThread  : 1
AIAskThread              : 0-1 (sorgu sırasında)
────────────────────────────
Toplam                   : ~8-9 thread
```

---

## 🎯 Gelecek Geliştirmeler

### Önerilen İyileştirmeler
1. **Multi-GPS Fusion** — İkinci GPS ile hedge modu
2. **Path Planning** — A* algoritması ile rota optimizasyonu
3. **SLAM Entegrasyonu** — Lidar + IMU ile harita oluşturma
4. **Fine-Tuned Model** — 1000+ örnek sonrası `gaca-tuned` modeli
5. **WebSocket API** — Uzaktan izleme (web arayüzü)
6. **ROS2 Bridge** — ROS ekosistemi entegrasyonu

---

## 📜 Lisans ve Katkı

**Geliştirici:** GACA Ekibi  
**Framework:** PyQt5 + MAVLink + ZED SDK + Ollama  

Telif hakkı (c) 2027 Muhammed Okbi. Bu proje [Muhammed Okbi Lisansı 1.0](LICENSE) ile paylaşılır.

- **Kişisel kullanım:** ticari olmayan, kendi başına kullanım serbesttir.
- **Okul, üniversite, araştırma ve kurumlar:** ya Muhammed Okbi adı görünür biçimde yazılır ya da önceden yazılı izin alınır.
- **Paylaşma:** değiştirilmiş olsa bile her kopyada lisans ve şu satır kalır:
  `Copyright (c) 2027 Muhammed Okbi (https://github.com/Muhammedokbi)`
- **Ticari kullanım:** para kazanmak için veya şirkette kullanmadan önce yazılı izin şarttır.
- **İzin için iletişim:** [https://muhammedokbi.github.io/profile/](https://muhammedokbi.github.io/profile/)
- Başkalarına ait kütüphane, model, görsel ve yazı tipleri bu lisansa girmez, kendi lisanslarında kalır. Başkasına ait olanlar: `rtk/venv`, `rtk/gaca_env` ve `rtk/gaca_yeniden` içindeki Python paketleri. Bu değişiklikten önce MIT ile alınmış kopyalar MIT lisansında kalır.

**English:** Personal noncommercial use is free. Schools, universities, researchers and institutions must either visibly credit Muhammed Okbi or get prior written permission. Shared copies must keep the license and the copyright line above. Commercial use needs prior written permission: [contact](https://muhammedokbi.github.io/profile/). Third-party parts keep their own licenses.

**Katkıda bulunmak için:**
1. Fork yapın
2. Feature branch oluşturun (`git checkout -b feature/yenilik`)
3. Commit atın (`git commit -m 'Yeni özellik: X'`)
4. Push edin (`git push origin feature/yenilik`)
5. Pull request açın

---

**Son Güncelleme:** 2026-04-23  
**Sürüm:** 2.1.0  
**Test Ortamı:** Ubuntu 24.04, Python 3.12, PyQt5 5.15