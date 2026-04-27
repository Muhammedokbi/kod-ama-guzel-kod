"""
Araç Kontrol Paneli
────────────────────
• Tek ekranda tam görünüm — kaydırma yok
• Sol sütun  : kontrol + log + çevre görüş
• Orta sütun : GPS / RTK metrikleri + pusula
• Sağ sütun  : canlı grafikler + IMU + ZED
"""

import sys, os, glob, subprocess, socket, math, datetime, struct, threading
from collections import deque

# ── TÜM KAYITLAR İÇİN ORTAK KLASÖR ─────────────────────
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_KAYIT_DIR  = os.path.join(_SCRIPT_DIR, "Kayitli-Veri")
os.makedirs(_KAYIT_DIR, exist_ok=True)

def kayit_yolu(dosya_adi: str) -> str:
    """Verilen dosya adını Kayitli-Veri/ altına yönlendirir."""
    return os.path.join(_KAYIT_DIR, dosya_adi)

import serial.tools.list_ports
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QFrame, QLabel, QPushButton,
    QComboBox, QTextEdit, QSizePolicy, QDoubleSpinBox, QLineEdit
)

# GACA AI modülü — aynı klasördeki gaca_ai.py'yi kullanır
try:
    import gaca_ai
    # CSV dosyalarının her zaman bu scriptin yanında aranmasını garantile
    gaca_ai.set_base_dir(os.path.dirname(os.path.abspath(__file__)))
    GACA_AI_OK = True
except Exception as _e:
    GACA_AI_OK = False
    _gaca_ai_err = str(_e)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QTimer, QPointF
from PyQt5.QtGui import QFont, QPainter, QPen, QColor, QPolygonF, QBrush, QPixmap, QPainterPath

# ══════════════════════════════════════════════════════
#  TEMA  — tüm renkler tek yerde
# ══════════════════════════════════════════════════════
class T:
    BG0    = "#080808"   # pencere arka planı
    BG1    = "#101010"   # panel
    BG2    = "#161616"   # kart
    BG3    = "#1e1e1e"   # hover
    LINE   = "#242424"   # ayraç / border
    TEXT   = "#d8d8d8"
    MUTED  = "#505050"
    DIM    = "#303030"

    # Aksanlar — düşük doygunluk, göz yormaz
    GREEN  = "#2ecc71"
    BLUE   = "#3b9eff"
    AMBER  = "#e6a817"
    RED    = "#e05252"
    TEAL   = "#1abc9c"
    PURPLE = "#9b6dff"
    PINK   = "#d45f9e"

    MONO = "'Courier New','DejaVu Sans Mono',monospace"
    SANS = "'Segoe UI','Ubuntu',sans-serif"

    @staticmethod
    def fix(n):
        return {
            0: ("No Fix",    T.RED),
            1: ("Dead Reck", "#e07020"),
            2: ("2D Fix",    T.AMBER),
            3: ("3D Fix",    "#c8c820"),
            4: ("DGPS",      "#80c8ff"),
            5: ("Float RTK", T.BLUE),
            6: ("Fixed RTK", T.GREEN),
        }.get(n, ("?", T.MUTED))


# ══════════════════════════════════════════════════════
#  KÜÇÜK BİLEŞENLER
# ══════════════════════════════════════════════════════

def hdiv():
    f = QFrame(); f.setFrameShape(QFrame.HLine)
    f.setFixedHeight(1)
    f.setStyleSheet(f"background:{T.LINE}; border:none;")
    return f

def vdiv():
    f = QFrame(); f.setFrameShape(QFrame.VLine)
    f.setFixedWidth(1)
    f.setStyleSheet(f"background:{T.LINE}; border:none;")
    return f

def sec_label(txt):
    l = QLabel(txt)
    l.setStyleSheet(f"color:{T.MUTED}; font-size:9px; letter-spacing:1.5px; font-family:{T.SANS};")
    return l


class Dot(QLabel):
    def __init__(self, txt="—", color=None):
        super().__init__(f"● {txt}")
        self._style(color or T.MUTED)
    def update(self, txt, color):
        self.setText(f"● {txt}")
        self._style(color)
    def _style(self, c):
        self.setStyleSheet(f"color:{c}; font-size:10px; font-family:{T.SANS};")


class Card(QWidget):
    """Koyu arka planlı küçük metrik kutusu."""
    def __init__(self, label, fs=14):
        super().__init__()
        self.setStyleSheet(f"background:{T.BG2}; border-radius:4px;")
        lay = QVBoxLayout(self); lay.setContentsMargins(8,5,8,5); lay.setSpacing(1)
        self._l = QLabel(label)
        self._l.setStyleSheet(f"color:{T.MUTED}; font-size:9px; font-family:{T.SANS};")
        self._v = QLabel("—")
        self._v.setStyleSheet(f"color:{T.TEXT}; font-size:{fs}px; font-weight:bold; font-family:{T.MONO};")
        lay.addWidget(self._l); lay.addWidget(self._v)

    def set(self, v, color=None):
        self._v.setText(str(v))
        if color:
            self._v.setStyleSheet(f"color:{color}; font-size:14px; font-weight:bold; font-family:{T.MONO};")

    def reset(self):
        self._v.setText("—")
        self._v.setStyleSheet(f"color:{T.TEXT}; font-size:14px; font-weight:bold; font-family:{T.MONO};")


class LogBox(QTextEdit):
    MAX = 200
    def __init__(self, h=110):
        super().__init__(); self.setReadOnly(True)
        if h > 0:
            self.setFixedHeight(h)
        self.setLineWrapMode(QTextEdit.WidgetWidth)  # uzun satırları sar
        self._n = 0
        self.setStyleSheet(f"""
            QTextEdit {{ background:{T.BG0}; color:{T.GREEN};
                border:1px solid {T.LINE}; border-radius:4px;
                padding:4px; font-family:{T.MONO}; font-size:10px; }}
            QScrollBar:vertical {{ width:4px; background:{T.BG1}; }}
            QScrollBar::handle:vertical {{ background:{T.DIM}; border-radius:2px; }}
        """)
    def log(self, msg, color=None):
        self._n += 1
        if self._n > self.MAX: self.clear(); self._n = 1
        color = color or T.GREEN
        # HTML escape
        safe = (str(msg).replace("&","&amp;")
                         .replace("<","&lt;")
                         .replace(">","&gt;"))
        # Satır sonlarını HTML <br>'a çevir → çok satırlı LLM cevapları düzgün görünsün
        safe = safe.replace("\n", "<br>")
        # white-space: pre-wrap sayesinde boşluklar ve girintiler de korunur
        self.append(f'<div style="color:{color}; white-space:pre-wrap;">{safe}</div>')
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())


class CtrlBtn(QPushButton):
    """Kontrol butonu — ince border, yarı şeffaf bg."""
    def __init__(self, txt, accent, h=30):
        super().__init__(txt)
        self.setFixedHeight(h)
        a = accent
        self.setStyleSheet(f"""
            QPushButton {{ background:{a}15; color:{a}; border:1px solid {a}50;
                border-radius:4px; font-size:11px; font-family:{T.SANS};
                padding:0 10px; }}
            QPushButton:hover   {{ background:{a}28; border-color:{a}aa; }}
            QPushButton:pressed {{ background:{a}40; }}
            QPushButton:disabled{{ color:{T.DIM}; border-color:{T.LINE}; background:{T.BG1}; }}
        """)


class ModeBtn(QPushButton):
    """Büyük mod butonu — başlık + alt yazı."""
    def __init__(self, title, sub, accent):
        super().__init__()
        a = accent
        self.setFixedHeight(62)
        self.setText(f"{title}\n{sub}")
        self.setStyleSheet(f"""
            QPushButton {{ background:{a}12; color:{a}; border:1px solid {a}40;
                border-radius:6px; font-size:11px; font-weight:bold;
                font-family:{T.SANS}; padding:8px 12px; text-align:left; line-height:1.5; }}
            QPushButton:hover   {{ border-color:{a}99; background:{a}20; }}
            QPushButton:pressed {{ background:{a}35; }}
            QPushButton:disabled{{ color:{T.DIM}; border-color:{T.LINE}; background:{T.BG1}; }}
        """)


# ══════════════════════════════════════════════════════
#  PUSULA
# ══════════════════════════════════════════════════════
class Compass(QWidget):
    S = 96
    def __init__(self):
        super().__init__()
        self._pitch = 0.0
        self._roll = 0.0
        self.setFixedSize(self.S, self.S)
        self.setStyleSheet(f"background:{T.BG2}; border-radius:{self.S//2}px;")

    def set(self, pitch, roll):
        self._pitch = pitch
        self._roll = roll
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cx = cy = self.S // 2
        r = cx - 2
        
        # Dairesel kırpma (clipping) oluştur
        path = QPainterPath()
        path.addEllipse(cx - r, cy - r, r * 2, r * 2)
        p.setClipPath(path)
        
        # Gökyüzü ve Yer renkleri
        sky_color = QColor(60, 130, 200)
        gnd_color = QColor(100, 60, 30)
        
        p.save()
        p.translate(cx, cy)
        p.rotate(self._roll)
        
        px_per_deg = 1.8
        pitch_y = self._pitch * px_per_deg
        p.translate(0, pitch_y)
        
        rect_size = self.S * 2
        # Gökyüzü (üst)
        p.fillRect(-rect_size, -rect_size, rect_size*2, rect_size, sky_color)
        # Yer (alt)
        p.fillRect(-rect_size, 0, rect_size*2, rect_size, gnd_color)
        
        # Ufuk çizgisi
        p.setPen(QPen(Qt.white, 2))
        p.drawLine(-rect_size, 0, rect_size, 0)
        
        # Pitch (Yunuslama) çizgileri
        p.setPen(QPen(Qt.white, 1))
        p.setFont(QFont("Segoe UI", 7))
        for pt in [10, 20, 30, 40]:
            y_up = -pt * px_per_deg
            p.drawLine(-12, int(y_up), 12, int(y_up))
            p.drawText(-26, int(y_up)+3, str(pt))
            p.drawText(14, int(y_up)+3, str(pt))
            
            y_down = pt * px_per_deg
            p.drawLine(-12, int(y_down), 12, int(y_down))
            p.drawText(-26, int(y_down)+3, str(pt))
            p.drawText(14, int(y_down)+3, str(pt))
            
        p.restore()
        p.setClipping(False)
        
        # Dış çerçeve
        p.setPen(QPen(QColor(T.LINE), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(cx - r, cy - r, r * 2, r * 2)
        
        # Ortadaki uçak (turuncu referans)
        p.setPen(QPen(QColor(255, 120, 0), 2))
        p.setBrush(QBrush(QColor(255, 120, 0)))
        
        # Sol kanat
        p.drawLine(cx - 30, cy, cx - 8, cy)
        p.drawLine(cx - 8, cy, cx - 8, cy + 6)
        # Sağ kanat
        p.drawLine(cx + 8, cy, cx + 30, cy)
        p.drawLine(cx + 8, cy, cx + 8, cy + 6)
        # Merkez üçgen
        p.drawPolygon(QPolygonF([QPointF(cx, cy - 4), QPointF(cx - 4, cy + 2), QPointF(cx + 4, cy + 2)]))


# ══════════════════════════════════════════════════════
#  SPARKLINE
# ══════════════════════════════════════════════════════
class Spark(QWidget):
    N = 80
    def __init__(self, color=T.BLUE, h=40):
        super().__init__()
        self._d = deque([0.0]*self.N, maxlen=self.N)
        self._c = QColor(color)
        self.setFixedHeight(h)
        self.setStyleSheet(f"background:{T.BG0}; border-radius:3px;")

    def push(self, v):
        self._d.append(max(0.0, v)); self.update()

    def stats(self):
        d = [x for x in self._d if x > 0]
        if not d: return dict(now=0.0, avg=0.0, max=0.0, std=0.0)
        avg = sum(d)/len(d)
        return dict(now=list(self._d)[-1], avg=avg,
                    max=max(d),
                    std=math.sqrt(sum((x-avg)**2 for x in d)/len(d)))

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        w,h = self.width(), self.height()
        d = list(self._d)
        mx = max(d) if max(d) > 0 else 0.001
        pts = [QPointF(i/(len(d)-1)*w, h-2-(v/mx)*(h-4)) for i,v in enumerate(d)]
        fc = QColor(self._c); fc.setAlpha(28)
        fp = [QPointF(0,h)] + pts + [QPointF(w,h)]
        p.setBrush(QBrush(fc)); p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF(fp))
        p.setPen(QPen(self._c, 1.4))
        for i in range(len(pts)-1): p.drawLine(pts[i], pts[i+1])
        if pts:
            p.setBrush(QBrush(self._c)); p.setPen(Qt.NoPen)
            p.drawEllipse(pts[-1], 2.5, 2.5)


# ══════════════════════════════════════════════════════
#  CANLI GRAFİK  (gömülü, kaydırma yok)
# ══════════════════════════════════════════════════════
class Chart(QWidget):
    N = 100
    def __init__(self, title, unit="", color=T.BLUE):
        super().__init__()
        self._d = deque([0.0]*self.N, maxlen=self.N)
        self._title = title; self._unit = unit
        self._c = QColor(color)
        self.setStyleSheet(f"background:{T.BG0}; border-radius:4px;")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def push(self, v): self._d.append(v); self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        W,H = self.width(), self.height()
        PAD = 3; d = list(self._d)

        # grid
        p.setPen(QPen(QColor(T.LINE), 1))
        for i in range(1,4): p.drawLine(PAD, H*i//4, W-PAD, H*i//4)

        # başlık
        p.setPen(QColor(T.MUTED)); p.setFont(QFont(T.SANS, 7))
        p.drawText(PAD+4, 12, self._title)

        if len(set(d)) <= 1: return
        mn,mx = min(d),max(d); rng=(mx-mn) or 1.0
        mn -= rng*0.1; mx += rng*0.1; rng=mx-mn

        def gy(v): return H-PAD-((v-mn)/rng)*(H-PAD*2)

        # min/max etiket
        p.setFont(QFont("Courier New", 7))
        p.drawText(PAD+4, H-3, f"{mn:.1f}")
        p.drawText(PAD+4, 22, f"{mx:.1f}{self._unit}")

        pts=[QPointF(PAD+i/(len(d)-1)*(W-PAD*2), gy(v)) for i,v in enumerate(d)]

        # fill
        fp=[QPointF(PAD,H-PAD)]+pts+[QPointF(W-PAD,H-PAD)]
        fc=QColor(self._c); fc.setAlpha(22)
        p.setBrush(QBrush(fc)); p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF(fp))

        # çizgi
        p.setPen(QPen(self._c,1.6))
        for i in range(len(pts)-1): p.drawLine(pts[i],pts[i+1])

        # son değer
        if pts:
            lv=d[-1]; lp=pts[-1]
            p.setBrush(QBrush(QColor(T.RED))); p.setPen(Qt.NoPen)
            p.drawEllipse(lp,3,3)
            p.setPen(QColor(T.TEXT)); p.setFont(QFont("Courier New",7,QFont.Bold))
            p.drawText(int(lp.x())+5,int(lp.y())+4,f"{lv:.2f}{self._unit}")


# ══════════════════════════════════════════════════════
#  IMU TABLOSU (kompakt)
# ══════════════════════════════════════════════════════
class ImuTable(QWidget):
    imu_sig = pyqtSignal(float, float)  # pitch, roll
    AXES = ["R","P","Y","AX","AY","AZ"]

    def __init__(self):
        super().__init__()
        self._hist = {k: deque(maxlen=50) for k in self.AXES}
        self._csv  = None
        self._build()

    def _build(self):
        lay = QVBoxLayout(self); lay.setContentsMargins(0,0,0,0); lay.setSpacing(8)

        hdr = QHBoxLayout()
        t = QLabel("IMU / SENSÖR")
        t.setStyleSheet(f"color:{T.TEXT}; font-size:12px; font-weight:bold; letter-spacing:1px;")
        hdr.addWidget(t); hdr.addStretch()
        self.rec_btn = CtrlBtn("● REC", T.RED, 26)
        self.rec_btn.setCheckable(True)
        self.rec_btn.toggled.connect(self._toggle)
        hdr.addWidget(self.rec_btn)
        lay.addLayout(hdr)

        g = QGridLayout(); g.setSpacing(6); g.setContentsMargins(0,0,0,0)
        for ci,h in enumerate(["","anlık","min","max","std"]):
            l=QLabel(h.upper()); l.setStyleSheet(f"color:{T.DIM}; font-size:11px; font-weight:bold;")
            g.addWidget(l,0,ci)

        self._cells = {}
        for ri,key in enumerate(self.AXES,1):
            kl=QLabel(key); kl.setStyleSheet(f"color:{T.MUTED}; font-size:13px; font-weight:bold;")
            g.addWidget(kl,ri,0)
            self._cells[key]=[]
            for ci in range(4):
                l=QLabel("—"); l.setStyleSheet(f"color:{T.TEXT}; font-size:14px; font-family:{T.MONO};")
                g.addWidget(l,ri,ci+1); self._cells[key].append(l)
        lay.addLayout(g)

    def _toggle(self, on):
        if on:
            ts=datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            path=kayit_yolu(f"IMU_{ts}.csv")
            try:
                self._csv=open(path,"w",encoding="utf-8")
                self._csv.write("timestamp,"+",".join(self.AXES)+"\n")
                self.rec_btn.setText("■ STOP")
            except: self.rec_btn.setChecked(False)
        else:
            if self._csv: self._csv.close(); self._csv=None
            self.rec_btn.setText("● REC")

    def parse(self, msg):
        if "IMU:" not in msg: return
        try:
            raw={}
            for tok in msg.split("IMU:")[1].strip().split():
                if ":" in tok:
                    k,v=tok.split(":",1); raw[k]=float(v)
            row=[]
            for key in self.AXES:
                val=raw.get(key,0.0); q=self._hist[key]; q.append(val)
                avg=sum(q)/len(q)
                std=math.sqrt(sum((x-avg)**2 for x in q)/len(q))
                c=T.RED if std>5 else T.GREEN if std<1 else T.TEXT
                cells=self._cells[key]
                cells[0].setText(f"{val:.1f}")
                cells[1].setText(f"{min(q):.1f}")
                cells[2].setText(f"{max(q):.1f}")
                cells[3].setText(f"{std:.2f}")
                cells[3].setStyleSheet(f"color:{c}; font-size:14px; font-family:{T.MONO};")
                row.append(str(val))
            if self._csv and self.rec_btn.isChecked():
                ts=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                self._csv.write(f"{ts},{','.join(row)}\n"); self._csv.flush()
            self.imu_sig.emit(raw.get("P",0.0), raw.get("R",0.0))
        except: pass


# ══════════════════════════════════════════════════════
#  THREAD'LER
# ══════════════════════════════════════════════════════

class MavThread(QThread):
    data  = pyqtSignal(dict)
    log   = pyqtSignal(str, str)

    def __init__(self, port):
        super().__init__(); self._port=port; self._run=True

    def run(self):
        try:
            from pymavlink import mavutil
            self.log.emit(f"MAVLink → {self._port}", T.BLUE)
            conn=mavutil.mavlink_connection(self._port, baud=57600)
            s=dict(lat=0.,lon=0.,alt=0.,hdg=0.,spd=0.,pitch=0.,roll=0.,yaw=0.,ax=0.,ay=0.,az=0.,
                   sats=0,fix_type=0,hdop=99.,vdop=99.,herr=0.,verr=0.)
            while self._run:
                msg=conn.recv_match(
                    type=["GLOBAL_POSITION_INT","GPS_RAW_INT","GPS2_RAW","ATTITUDE","RAW_IMU","HIGHRES_IMU"],
                    blocking=True, timeout=2)
                if not msg: continue
                t=msg.get_type()
                if t=="GLOBAL_POSITION_INT":
                    s["lat"]=msg.lat/1e7; s["lon"]=msg.lon/1e7
                    s["alt"]=msg.alt/1000.; s["spd"]=math.sqrt(msg.vx**2+msg.vy**2)/100.
                    if msg.hdg!=65535: s["hdg"]=msg.hdg/100.
                elif t in("GPS_RAW_INT","GPS2_RAW"):
                    s["fix_type"]=msg.fix_type; s["sats"]=msg.satellites_visible
                    if msg.eph!=65535: s["hdop"]=s["herr"]=msg.eph/100.
                    if msg.epv!=65535: s["vdop"]=s["verr"]=msg.epv/100.
                elif t=="ATTITUDE":
                    s["pitch"]=math.degrees(msg.pitch); s["roll"]=math.degrees(msg.roll); s["yaw"]=math.degrees(msg.yaw)
                elif t=="HIGHRES_IMU":
                    s["ax"]=msg.xacc; s["ay"]=msg.yacc; s["az"]=msg.zacc
                elif t=="RAW_IMU":
                    if s.get("ax",0)==0.0:
                        s["ax"]=msg.xacc/1000.0; s["ay"]=msg.yacc/1000.0; s["az"]=msg.zacc/1000.0
                self.data.emit(dict(s))
        except Exception as e:
            self.log.emit(f"MAVLink hata: {e}", T.RED)

    def stop(self): self._run=False


class GpsDetect(QThread):
    found = pyqtSignal(str)
    log   = pyqtSignal(str, str)

    def run(self):
        self.log.emit("GPS taranıyor...", T.AMBER)
        cands=[]
        for p in serial.tools.list_ports.comports():
            desc=(p.description or "").lower()
            if any(k in desc for k in["ardupilot","pixhawk","3dr","mavlink","cube","gps"]):
                cands.insert(0,p.device)
            elif "acm" in p.device.lower() or "usb" in desc:
                cands.append(p.device)
        if not cands:
            cands=sorted(set(glob.glob("/dev/ttyACM*")+glob.glob("/dev/ttyUSB*")))
        for port in cands:
            try:
                import serial as _s
                s=_s.Serial(port,57600,timeout=2); d=s.read(64); s.close()
                if d:
                    self.log.emit(f"GPS: {port}", T.GREEN)
                    self.found.emit(port); return
            except: continue
        if cands: self.log.emit(f"Varsayılan: {cands[0]}", T.AMBER); self.found.emit(cands[0])
        else: self.log.emit("GPS bulunamadı!", T.RED); self.found.emit("")


class TcpThread(QThread):
    status = pyqtSignal(bool, str)
    def __init__(self, ip, port):
        super().__init__(); self._ip=ip; self._port=port; self._s=None; self._run=True
    def run(self):
        try:
            self._s=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            self._s.settimeout(5); self._s.connect((self._ip,self._port))
            self.status.emit(True,f"TCP bağlı → {self._ip}:{self._port}")
            while self._run: self.msleep(500)
        except Exception as e: self.status.emit(False,f"TCP: {e}")
    def stop(self):
        self._run=False
        if self._s:
            try: self._s.close()
            except: pass


class UdpThread(QThread):
    frame = pyqtSignal(bytes)
    def __init__(self, port):
        super().__init__(); self._port=port; self._run=True
    def run(self):
        sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:
            sock.bind(("0.0.0.0",self._port)); sock.settimeout(0.5)
            while self._run:
                try: d,_=sock.recvfrom(65536);
                except socket.timeout: continue
                if d: self.frame.emit(d)
        except: pass
        finally: sock.close()
    def stop(self): self._run=False


# ══════════════════════════════════════════════════════
#  BEV (Bird's-Eye View) GÖRÜNÜMÜ — Sol+Sağ ZED panorama
# ══════════════════════════════════════════════════════
class BevView(QWidget):
    """
    bev.py tarafından UDP 12348'e gönderilen panorama JPEG'ini gösterir.
    Sol/sağ kör nokta mesafelerine göre üzerine renkli durum şeritleri çizer.
    """
    def __init__(self):
        super().__init__()
        self._pixmap = None
        self._sol_dist = 999.0
        self._sag_dist = 999.0
        self.ENGEL_MESAFE = 3.0   # bev.py ile aynı varsayılan
        self.setStyleSheet(
            f"background:{T.BG1}; border:1px solid {T.LINE}; border-radius:4px;")
        self.setMinimumHeight(180)

    def update_frame(self, data: bytes):
        px = QPixmap()
        if px.loadFromData(data):
            self._pixmap = px
            self.update()

    def update_distances(self, sol: float, sag: float):
        self._sol_dist = sol
        self._sag_dist = sag
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()

        # Arka plan
        p.fillRect(0, 0, W, H, QColor(15, 15, 15))

        # Pixmap çiz (kenarlardan kırparak widget'ı tamamen doldur)
        if self._pixmap is not None:
            scaled = self._pixmap.scaled(W, H,
                                         Qt.KeepAspectRatio,
                                         Qt.SmoothTransformation)
            # Ortala (kırpılan kısımlar simetrik olsun)
            x = (W - scaled.width()) // 2
            y = (H - scaled.height()) // 2
            # Sadece widget alanını çiz (taşma engelle)
            p.setClipRect(0, 0, W, H)
            p.drawPixmap(x, y, scaled)
            p.setClipping(False)
        else:
            p.setPen(QColor(80, 80, 80))
            p.setFont(QFont(T.SANS, 10))
            p.drawText(0, 0, W, H, Qt.AlignCenter, "BEV bekleniyor…\n(bev.py başlatılıyor)")

        # Sol/sağ uyarı şeritleri — sadece GERÇEK mesafe geldiğinde göster.
        # 100m+ = placeholder ("veri yok" / görsel-only mod) → şerit ve yazı gizle.
        veri_var = self._sol_dist < 100 or self._sag_dist < 100

        if veri_var:
            def _color(d):
                if d >= 100:                       return QColor(70, 70, 70)
                if d < self.ENGEL_MESAFE * 0.625:  return QColor(220, 30, 30)
                if d < self.ENGEL_MESAFE:          return QColor(230, 168, 23)
                return QColor(46, 204, 113)

            bar_w = 6
            p.fillRect(0, 0, bar_w, H, _color(self._sol_dist))
            p.fillRect(W - bar_w, 0, bar_w, H, _color(self._sag_dist))

            # Mesafe yazıları (alt köşelerde)
            p.setFont(QFont("Courier New", 9, QFont.Bold))
            p.setPen(QColor(255, 255, 255))
            sol_txt = f"SOL: {self._sol_dist:.1f}m" if self._sol_dist < 100 else "SOL: --"
            sag_txt = f"SAĞ: {self._sag_dist:.1f}m" if self._sag_dist < 100 else "SAĞ: --"
            p.drawText(bar_w + 6, H - 8, sol_txt)
            fm = p.fontMetrics()
            p.drawText(W - bar_w - 6 - fm.horizontalAdvance(sag_txt), H - 8, sag_txt)

            # Toplam kör nokta uyarısı
            sol_alert = self._sol_dist < self.ENGEL_MESAFE and self._sol_dist < 100
            sag_alert = self._sag_dist < self.ENGEL_MESAFE and self._sag_dist < 100
            if sol_alert or sag_alert:
                p.setPen(QPen(QColor(255, 40, 40), 3))
                p.setBrush(Qt.NoBrush)
                p.drawRect(2, 2, W - 4, H - 4)


# ══════════════════════════════════════════════════════
#  TOAST — geçici bildirim baloncuğu (kopyalama onayı)
# ══════════════════════════════════════════════════════
class Toast(QLabel):
    """Üst pencerenin altında kısa süreli yarı saydam mesaj."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setStyleSheet(
            "background: rgba(46,204,113,235); color: white;"
            "padding: 10px 18px; border-radius: 8px;"
            "font-family: 'JetBrains Mono'; font-size: 12px; font-weight: bold;")
        self.setAlignment(Qt.AlignCenter)
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_msg(self, text, duration_ms=1500):
        self.setText(text)
        self.adjustSize()
        if self.parent():
            pw, ph = self.parent().width(), self.parent().height()
            sw = self.sizeHint().width()
            sh = self.sizeHint().height()
            self.move((pw - sw) // 2, ph - sh - 80)
        self.show()
        self.raise_()
        self._timer.start(duration_ms)


# ══════════════════════════════════════════════════════
#  HARİTA GÖRÜNÜMÜ — QGIS .gpkg yol noktaları
# ══════════════════════════════════════════════════════
class MapView(QWidget):
    """
    konum.gpkg → krem noktalar (sabit harita).

    Etkileşim yok — harita donuk. Görünümü değiştiren tek yol:
      • Üst sağda 'Araca Kilitlen' butonu  → araç merkezde, yakın zoom
      • Tekrar basılırsa                    → eski (varsayılan) görünüm

    Çizilenler:
      • Krem/bej noktalar             : konum.gpkg'deki harita verisi
      • Kırmızı nokta + heading oku   : araç anlık GPS konumu
      • Kırmızı 5m çizgi + X          : engel işaretleri
    """
    coord_copied = pyqtSignal(str)   # (kullanılmıyor — kalıyor uyumluluk için)

    # SABİT görünüm parametreleri — kullanıcı dokunamaz.
    DEFAULT_ROTATION_DEG = 130.0
    DEFAULT_ZOOM         = 1.64

    def __init__(self):
        super().__init__()
        self._points = []        # [(lat, lon), ...]
        self._lat_min = self._lat_max = None
        self._lon_min = self._lon_max = None
        self._car_lat = None
        self._car_lon = None
        self._car_heading = 0.0

        # Görsel dönüştürme state'i — SABİT (kullanıcı dokunamaz)
        # Sadece "Araca Kilitlen" butonu zoom_locked'i değiştirir.
        self.rotation_deg = self.DEFAULT_ROTATION_DEG
        self._zoom        = self.DEFAULT_ZOOM
        self._pan_x       = 0.0
        self._pan_y       = 0.0

        # Araca kilitleme modu — True ise araç haritanın merkezinde durur,
        # zoom yakınlaştırılır. False ise normal sabit görünüm.
        self.locked_to_vehicle = False
        self.LOCK_ZOOM = 4.0   # kilitliyken yakınlaştırma katsayısı (DEFAULT_ZOOM × ?)

        # Engel işaretleri — her biri:
        #   {"lat": ..., "lon": ..., "hdg": ..., "dist": ...,
        #    "ts": "2026-04-27 17:30:42"}
        # paintEvent her engelin GPS noktasından heading yönünde 5m kırmızı
        # çizgi (şerit-kapatma efekti) çizer.
        self._obstacles = []
        self.OBSTACLE_LINE_M = 5.0   # haritada gösterilen kırmızı çizgi uzunluğu

        # Etkileşim KAPALI — harita sabit, donuk
        self.setStyleSheet(
            f"background:{T.BG1}; border:1px solid {T.LINE}; border-radius:4px;")
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    # ── Veri yükleme ───────────────────────────────────
    def load(self, gpkg_path=None, route_csv_path=None):
        """Yalnızca GPKG yüklenir (rota artık kullanılmıyor)."""
        if gpkg_path and os.path.exists(gpkg_path):
            try:
                self._load_gpkg(gpkg_path)
                print(f"[MapView] {os.path.basename(gpkg_path)} → {len(self._points)} nokta")
            except Exception as ex:
                print(f"[MapView] GPKG hata: {ex}")

        if self._points:
            lats = [p[0] for p in self._points]
            lons = [p[1] for p in self._points]
            self._lat_min, self._lat_max = min(lats), max(lats)
            self._lon_min, self._lon_max = min(lons), max(lons)
            # %5 padding
            dlat = (self._lat_max - self._lat_min) * 0.05 or 0.0001
            dlon = (self._lon_max - self._lon_min) * 0.05 or 0.0001
            self._lat_min -= dlat; self._lat_max += dlat
            self._lon_min -= dlon; self._lon_max += dlon
        self.update()
        return len(self._points) > 0

    def _load_gpkg(self, path):
        """GPKG'den noktaları oku. konumlar tablosunda latitude/longitude
        kolonları zaten var (geom blob parse etmeye gerek yok).
        Read-only + nolock ile açılır → QGIS'in açık tuttuğu dosya
        güncel olarak okunur, cache'den eski veri gelmez."""
        import sqlite3
        self._points = []
        # URI ile read-only + nolock açılış (QGIS açıkken bile çalışır)
        try:
            con = sqlite3.connect(
                f"file:{path}?mode=ro&nolock=1&immutable=0",
                uri=True)
        except Exception:
            con = sqlite3.connect(path)
        cur = con.cursor()
        try:
            cur.execute("SELECT table_name FROM gpkg_contents WHERE data_type='features'")
            tables = [r[0] for r in cur.fetchall()]
        except Exception:
            tables = []

        for table in tables:
            cur.execute(f'PRAGMA table_info("{table}")')
            col_names = [c[1].lower() for c in cur.fetchall()]
            if "latitude" in col_names and "longitude" in col_names:
                cur.execute(f'SELECT latitude, longitude FROM "{table}"')
                for la, lo in cur.fetchall():
                    if la is not None and lo is not None:
                        try:
                            self._points.append((float(la), float(lo)))
                        except (TypeError, ValueError):
                            pass
        con.close()

    # ── Araç konumu ────────────────────────────────────
    def update_vehicle(self, lat, lon, heading=0.0):
        self._car_lat = lat
        self._car_lon = lon
        self._car_heading = heading
        self.update()

    # ── Engel işaretleri ───────────────────────────────
    def add_obstacle(self, lat, lon, heading, dist_m, ts=None):
        """Haritaya bir engel işareti ekle. heading = aracın o anki pusula yönü
        (0=kuzey, saat yönü pozitif). paintEvent bu noktadan heading yönünde
        OBSTACLE_LINE_M metrelik kırmızı çizgi çizer."""
        try:
            self._obstacles.append({
                "lat": float(lat), "lon": float(lon),
                "hdg": float(heading), "dist": float(dist_m),
                "ts": ts or "",
            })
            self.update()
        except (TypeError, ValueError):
            pass

    def clear_obstacles(self):
        self._obstacles = []
        self.update()

    def load_obstacles_from_csv(self, path):
        """CSV: tarih,saat,lat,lon,heading,mesafe — başlık varsa atlar."""
        if not os.path.exists(path):
            return 0
        import csv as _csv
        n = 0
        try:
            with open(path, "r", encoding="utf-8") as f:
                rdr = _csv.reader(f)
                for row in rdr:
                    if not row or row[0].lower().startswith("tarih"):
                        continue
                    try:
                        d, t, la, lo, hdg, dist = row[:6]
                        self._obstacles.append({
                            "lat": float(la), "lon": float(lo),
                            "hdg": float(hdg), "dist": float(dist),
                            "ts": f"{d} {t}",
                        })
                        n += 1
                    except (ValueError, IndexError):
                        continue
        except Exception:
            return 0
        self.update()
        return n

    # ── Koordinat <-> piksel dönüşümü (rotasyon + zoom + pan) ─────
    def _compute_transform(self, w, h):
        """Widget boyutuna göre fit-scale + zoom + rotasyon + pan parametreleri.
        Döndürür: (cx_ll, cy_ll, scale_eff, w, h)
          cx_ll, cy_ll : harita lat/lon merkezi (rotasyon ekseni)
          scale_eff    : piksel/derece (uniform, zoom çarpılmış)
        Pan ve rotasyon ayrı state'lerden okunur.
        """
        if self._lat_min is None:
            return None
        dlat = self._lat_max - self._lat_min
        dlon = self._lon_max - self._lon_min
        if dlat <= 0 or dlon <= 0:
            return None
        cx_ll = (self._lon_min + self._lon_max) / 2.0
        cy_ll = (self._lat_min + self._lat_max) / 2.0

        # Rotasyon sırasında bbox'ın döndürülmüş kapsayan dikdörtgeni widget'a
        # sığsın diye fit-scale'i ona göre hesaplıyoruz (1.0..√2 arası padding).
        rad = math.radians(self.rotation_deg)
        hw = (dlon / 2.0) * abs(math.cos(rad)) + (dlat / 2.0) * abs(math.sin(rad))
        hh = (dlon / 2.0) * abs(math.sin(rad)) + (dlat / 2.0) * abs(math.cos(rad))
        # Fit ölçek (px/derece), %96 marj ile
        fit_scale = min(w / (2 * hw), h / (2 * hh)) * 0.96
        scale_eff = fit_scale * self._zoom
        return cx_ll, cy_ll, scale_eff, w, h

    def _ll_to_xy(self, lat, lon, w, h, tr=None):
        if tr is None:
            tr = self._compute_transform(w, h)
        if tr is None:
            return None, None
        cx_ll, cy_ll, scale, _, _ = tr
        # Merkezden offset (derece cinsinden)
        ox = (lon - cx_ll)
        oy = (cy_ll - lat)   # ekran y aşağı pozitif
        # Rotasyon (saat yönü pozitif)
        rad = math.radians(self.rotation_deg)
        cos_r, sin_r = math.cos(rad), math.sin(rad)
        rx = ox * cos_r - oy * sin_r
        ry = ox * sin_r + oy * cos_r
        # Pikselle ölçekle, pan ekle, widget merkezine ofsetle
        px = w / 2.0 + rx * scale + self._pan_x
        py = h / 2.0 + ry * scale + self._pan_y
        return int(px), int(py)

    def _xy_to_ll(self, x, y, w, h):
        tr = self._compute_transform(w, h)
        if tr is None:
            return None, None
        cx_ll, cy_ll, scale, _, _ = tr
        # Widget merkezinden pan-düzeltilmiş pikselce uzaklık
        dx = (x - w / 2.0 - self._pan_x) / scale
        dy = (y - h / 2.0 - self._pan_y) / scale
        # Ters rotasyon
        rad = math.radians(-self.rotation_deg)
        cos_r, sin_r = math.cos(rad), math.sin(rad)
        ox = dx * cos_r - dy * sin_r
        oy = dx * sin_r + dy * cos_r
        lon = cx_ll + ox
        lat = cy_ll - oy
        return lat, lon

    # ── Araca Kilitlenme ───────────────────────────────
    def set_locked(self, locked: bool):
        """Araca kilitlenme modunu aç/kapat.
        - Açılınca  : zoom yakınlaşır, araç haritanın merkezinde tutulur
                      (paintEvent her karede pan'i araca göre günceller)
        - Kapanınca : zoom ve pan varsayılana döner, harita tekrar
                      sabit/merkezli görünür (130°, 1.64x)
        """
        self.locked_to_vehicle = bool(locked)
        if not self.locked_to_vehicle:
            # Eski varsayılan görünüme dön
            self.rotation_deg = self.DEFAULT_ROTATION_DEG
            self._zoom        = self.DEFAULT_ZOOM
            self._pan_x       = 0.0
            self._pan_y       = 0.0
        else:
            # Yakınlaştır — pan paintEvent'te araç pozisyonuna göre hesaplanır
            self._zoom = self.DEFAULT_ZOOM * self.LOCK_ZOOM
        self.update()

    def toggle_lock(self):
        """Kilitleme modunu tersine çevir. Buton click handler'ı çağırır."""
        self.set_locked(not self.locked_to_vehicle)
        return self.locked_to_vehicle


    # ── Çizim ──────────────────────────────────────────
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(0, 0, W, H, QColor(15, 15, 15))

        if not self._points:
            p.setPen(QColor(120, 120, 120))
            p.setFont(QFont(T.SANS, 10))
            p.drawText(0, 0, W, H, Qt.AlignCenter,
                       "Harita yüklenmedi.\n(konum.gpkg bulunamadı)")
            return

        # Kilitli moddayken: pan'ı her karede araç widget merkezine gelecek
        # şekilde güncelle (araç GPS'i değişince harita da hareket eder).
        if self.locked_to_vehicle and self._car_lat is not None:
            # Önce pan=0 ile araç piksel pozisyonunu hesapla, sonra widget
            # merkezine gelecek kadar pan ekle.
            old_pan_x, old_pan_y = self._pan_x, self._pan_y
            self._pan_x = 0.0
            self._pan_y = 0.0
            cx_temp, cy_temp = self._ll_to_xy(self._car_lat, self._car_lon, W, H)
            if cx_temp is not None:
                self._pan_x = (W / 2.0) - cx_temp
                self._pan_y = (H / 2.0) - cy_temp
            else:
                # Araç çizilebilir değilse eski pan'ı geri yükle
                self._pan_x, self._pan_y = old_pan_x, old_pan_y

        # Transform'u bir kez hesapla (her nokta için tekrar hesaplama)
        tr = self._compute_transform(W, H)

        # Krem/bej renkli noktalar — boyut widget'a göre otomatik ölçeklenir
        # Noktalar ince çizilsin ki üst üste binip karmakarışık görünmesin
        r = max(2, min(W, H) // 160)        # 2..N px arası (daha küçük)
        p.setPen(QPen(QColor(136, 127, 108), 1))
        p.setBrush(QColor(190, 178, 151, 235))
        for la, lo in self._points:
            x, y = self._ll_to_xy(la, lo, W, H, tr)
            if x is not None:
                p.drawEllipse(x - r, y - r, r * 2, r * 2)

        # Engel işaretleri — kırmızı şerit-kapatma çizgileri
        # Her engel: araç o noktadan heading yönünde 5m ileri için kırmızı çizgi.
        # Heading'i lat/lon offsete çevirmek için: 1° lat ≈ 111000m,
        #                                          1° lon ≈ 111000m * cos(lat)
        if self._obstacles:
            for ob in self._obstacles:
                la0, lo0 = ob["lat"], ob["lon"]
                hdg = ob["hdg"]
                # heading: 0=kuzey, saat yönü +. Kuzey=+lat yönü, Doğu=+lon yönü.
                hdg_rad = math.radians(hdg)
                meters = self.OBSTACLE_LINE_M
                dlat = (meters * math.cos(hdg_rad)) / 111000.0
                dlon = (meters * math.sin(hdg_rad)) / (111000.0 * max(0.01, math.cos(math.radians(la0))))
                la1 = la0 + dlat
                lo1 = lo0 + dlon
                x0, y0 = self._ll_to_xy(la0, lo0, W, H, tr)
                x1, y1 = self._ll_to_xy(la1, lo1, W, H, tr)
                if x0 is None or x1 is None:
                    continue
                # Kalın yarı saydam dış çizgi (ışıma) + iç kalın kırmızı
                p.setPen(QPen(QColor(255, 30, 30, 90), 9, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(x0, y0, x1, y1)
                p.setPen(QPen(QColor(255, 50, 50), 4, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(x0, y0, x1, y1)
                # Başlangıç noktasında küçük X işareti (engel kaynağı)
                p.setPen(QPen(QColor(255, 255, 255), 2))
                p.drawLine(x0 - 4, y0 - 4, x0 + 4, y0 + 4)
                p.drawLine(x0 - 4, y0 + 4, x0 + 4, y0 - 4)

        # Araç (kırmızı nokta + yön oku) — anlık GPS konumu
        car_state = "yok"   # "yok" | "icerde" | "disarda"
        if self._car_lat is not None and self._car_lon is not None:
            cx, cy = self._ll_to_xy(self._car_lat, self._car_lon, W, H, tr)
            if cx is not None:
                # Bbox dışında mı? (widget kenarına clamp edip turuncu çiziyoruz)
                margin_px = 12
                outside = (cx < margin_px or cx > W - margin_px or
                           cy < margin_px or cy > H - margin_px)
                if outside:
                    car_state = "disarda"
                    cx = max(margin_px, min(W - margin_px, cx))
                    cy = max(margin_px, min(H - margin_px, cy))
                    fill_col = QColor(255, 140, 0)   # turuncu — harita dışı
                    glow_col = QColor(255, 140, 0, 80)
                else:
                    car_state = "icerde"
                    fill_col = QColor(255, 40, 40)   # parlak kırmızı
                    glow_col = QColor(255, 40, 40, 70)

                # 1) Yumuşak dış parıltı (görünürlüğü artırır)
                p.setPen(Qt.NoPen)
                p.setBrush(glow_col)
                p.drawEllipse(cx - 18, cy - 18, 36, 36)

                # 2) Yön oku — heading: kuzey=0, saat yönü pozitif.
                #    Haritayı 130° döndürdüğümüz için aynı dönüşü oka da uyguluyoruz
                #    ki gerçek pusula yönünü göstersin.
                rad = math.radians(self._car_heading + self.rotation_deg)
                ax_ = int(cx + 22 * math.sin(rad))
                ay_ = int(cy - 22 * math.cos(rad))
                p.setPen(QPen(QColor(255, 255, 255), 3))
                p.drawLine(cx, cy, ax_, ay_)
                p.setPen(QPen(fill_col, 2))
                p.drawLine(cx, cy, ax_, ay_)

                # 3) Beyaz dış halka + içte kırmızı dolgu (kalın çizgi, kontrast yüksek)
                p.setPen(QPen(QColor(255, 255, 255), 2.5))
                p.setBrush(fill_col)
                p.drawEllipse(cx - 8, cy - 8, 16, 16)
                # 4) İç beyaz nokta — odak verir
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255))
                p.drawEllipse(cx - 2, cy - 2, 4, 4)

        # Üst sol başlık — sade, sabit harita için
        p.setFont(QFont("Courier New", 8))
        info = f"{len(self._points)} pt"
        if self.locked_to_vehicle:
            info += "  •  🔒 ARACA KİLİTLİ"
        if self._obstacles:
            info += f"  •  ENGEL: {len(self._obstacles)}"
        if car_state == "icerde":
            info += f"  •  ARAÇ: {self._car_lat:.6f}, {self._car_lon:.6f}  hdg {self._car_heading:.0f}°"
            p.setPen(QColor(120, 230, 120))
        elif car_state == "disarda":
            info += "  •  ARAÇ: HARİTA DIŞINDA"
            p.setPen(QColor(255, 165, 0))
        else:
            info += "  •  ARAÇ: GPS bekleniyor"
            p.setPen(QColor(180, 180, 180))
        p.drawText(8, 14, info)




# ══════════════════════════════════════════════════════
#  LİDAR GÖRÜNÜMÜ (top-down radar)
# ══════════════════════════════════════════════════════
class LidarView(QWidget):
    """
    rslidar_points nokta bulutunu kuş bakışı (XY düzlemi) olarak çizer.
    Noktalar z yüksekliğine göre ROS/RViz tarzı renk skalasıyla boyanır:
      düşük z → mor/mavi → yeşil → sarı → turuncu → kırmızı → yüksek z
    • Araç merkezdedir; ilerisi yukarı (+X lidar = ekranda yukarı).
    • ENGEL_MESAFE metre içinde ve ±ENGEL_ACIKLIK derece koni içinde nokta
      varsa kırmızı uyarı çerçevesi gösterilir.
    """
    MAX_RANGE     = 15.0   # metre — görüntü ölçeği
    POINT_LIMIT   = 8000   # performans için max nokta
    Z_MIN         = -1.5   # renk skalası alt sınır (metre)
    Z_MAX         =  3.0   # renk skalası üst sınır (metre)

    obstacle_changed = pyqtSignal(bool)

    # ROS/RViz "rainbow" renk paleti: 0.0 → mor, 0.25→mavi, 0.5→yeşil,
    # 0.75→sarı/turuncu, 1.0→kırmızı
    _PALETTE = [
        (0.00, (148,  0, 211)),   # mor
        (0.15, (  0,  0, 255)),   # mavi
        (0.35, (  0, 255, 255)),  # cyan
        (0.50, (  0, 255,   0)),  # yeşil
        (0.65, (255, 255,   0)),  # sarı
        (0.80, (255, 128,   0)),  # turuncu
        (1.00, (255,   0,   0)),  # kırmızı
    ]

    def __init__(self):
        super().__init__()
        # (x, y, z) metre cinsinden
        self._points: list[tuple[float, float, float]] = []
        self._obstacle = False
        self._zed_obstacle_dist = 999.0
        self.setStyleSheet(f"background:#050a05; border:1px solid {T.LINE}; border-radius:4px;")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def update_zed_obstacle(self, distance: float):
        self._zed_obstacle_dist = distance
        self.update()

    @staticmethod
    def _z_to_color(z: float, z_min: float, z_max: float) -> QColor:
        """z değerini RViz rainbow paletine göre QColor'a çevirir."""
        t = max(0.0, min(1.0, (z - z_min) / max(z_max - z_min, 0.001)))
        pal = LidarView._PALETTE
        for i in range(len(pal) - 1):
            t0, c0 = pal[i]; t1, c1 = pal[i + 1]
            if t <= t1:
                f = (t - t0) / (t1 - t0)
                r = int(c0[0] + f * (c1[0] - c0[0]))
                g = int(c0[1] + f * (c1[1] - c0[1]))
                b = int(c0[2] + f * (c1[2] - c0[2]))
                return QColor(r, g, b)
        return QColor(*pal[-1][1])

    # Engel tespiti parametreleri
    ENGEL_MESAFE   = 2.30   # metre — bu mesafe içindeki nesneler engel
    ENGEL_ACIKLIK  = 25.0   # derece — araç önündeki koni yarı açısı (her yana)
    ENGEL_Z_MIN    = 0.10   # metre — zemin ve gürültü filtresi: bunun altı yok sayılır
    ENGEL_Z_MAX    = 2.50   # metre — tavan/dal gibi çok yüksek şeyler yok sayılır
    ENGEL_MIN_PTS  = 8      # koni içinde en az bu kadar nokta olmalı = gerçek engel

    def update_points(self, pts: list[tuple[float, float, float]]):
        """Ana thread'den çağrılır (signal ile). pts = [(x,y,z), …]"""
        self._points = pts

        # ── Engel kontrolü ──────────────────────────────────────────────
        # Sadece z filtreli (zemin + tavan dışı) ve koni içindeki noktalar sayılır
        engel_pts = 0
        for x, y, z in pts:
            # Zemin ve gürültü filtresi
            if z < self.ENGEL_Z_MIN or z > self.ENGEL_Z_MAX:
                continue
            # İleri yön kontrolü — lidar +X ileri
            if x <= 0:
                continue
            dist = math.hypot(x, y)
            if dist > self.ENGEL_MESAFE:
                continue
            # Koni açısı kontrolü
            angle = math.degrees(math.atan2(abs(y), x))
            if angle <= self.ENGEL_ACIKLIK:
                engel_pts += 1
                if engel_pts >= self.ENGEL_MIN_PTS:
                    break   # yeterli nokta bulundu, döngüden çık

        obs = engel_pts >= self.ENGEL_MIN_PTS
        if obs != self._obstacle:
            self._obstacle = obs
            self.obstacle_changed.emit(obs)
        self.update()

    def clear(self):
        self._points = []
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        cx, cy = W // 2, H // 2
        scale = min(W, H) / 2 / self.MAX_RANGE  # px / metre

        # ── Arka plan grid (ROS tarzı koyu yeşil ızgara) ──
        p.setPen(QPen(QColor(20, 40, 20), 1))
        grid_step_px = int(2.5 * scale)
        if grid_step_px > 5:
            x0 = cx % grid_step_px
            y0 = cy % grid_step_px
            for gx in range(x0, W, grid_step_px):
                p.drawLine(gx, 0, gx, H)
            for gy in range(y0, H, grid_step_px):
                p.drawLine(0, gy, W, gy)

        # ── Mesafe halkaları ──
        p.setBrush(Qt.NoBrush)
        for r_m in [2.5, 5.0, 7.5, 10.0, 15.0]:
            r_px = int(r_m * scale)
            # 2.3m engel halkası kırmızı kesik çizgi
            if abs(r_m - self.ENGEL_MESAFE) < 0.5:
                p.setPen(QPen(QColor(180, 60, 60), 1, Qt.DashLine))
            else:
                p.setPen(QPen(QColor(40, 80, 40), 1))
            p.drawEllipse(cx - r_px, cy - r_px, r_px * 2, r_px * 2)
            p.setPen(QColor(80, 120, 80))
            p.setFont(QFont("Courier New", 7))
            p.drawText(cx + r_px + 2, cy - 2, f"{r_m:.0f}m")

        # 2.3m halkasını ayrıca çiz (halka listesinde tam 2.5 var, 2.3 yok)
        r_engel_px = int(self.ENGEL_MESAFE * scale)
        p.setPen(QPen(QColor(180, 60, 60), 1, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(cx - r_engel_px, cy - r_engel_px, r_engel_px * 2, r_engel_px * 2)
        p.setPen(QColor(180, 60, 60))
        p.setFont(QFont("Courier New", 7))
        p.drawText(cx + r_engel_px + 2, cy + 10, f"{self.ENGEL_MESAFE}m")

        # ── Yatay / dikey eksen ──
        p.setPen(QPen(QColor(30, 70, 30), 1))
        p.drawLine(cx, 0, cx, H)
        p.drawLine(0, cy, W, cy)

        # ── Engel koni ──
        cone_color = QColor(220, 30, 30) if self._obstacle else QColor(120, 30, 30)
        cone_color.setAlpha(50 if self._obstacle else 25)
        p.setBrush(QBrush(cone_color))
        p.setPen(Qt.NoPen)
        half_a = self.ENGEL_ACIKLIK
        pts_cone = [QPointF(cx, cy)]
        r_cone = self.ENGEL_MESAFE * scale
        for deg in range(int(-half_a), int(half_a) + 1, 2):
            rad = math.radians(deg - 90)
            pts_cone.append(QPointF(cx + r_cone * math.cos(rad),
                                    cy + r_cone * math.sin(rad)))
        p.drawPolygon(QPolygonF(pts_cone))

        # ── Noktalar — yüksekliğe göre renkli ──
        raw = self._points[-self.POINT_LIMIT:]
        if raw:
            p.setPen(Qt.NoPen)
            for x, y, z in raw:
                sx = cx - y * scale
                sy = cy - x * scale
                if not (0 <= sx <= W and 0 <= sy <= H):
                    continue
                col = self._z_to_color(z, self.Z_MIN, self.Z_MAX)
                col.setAlpha(220)
                # Yakın noktalar biraz daha büyük
                dist = math.hypot(x, y)
                radius = 2.2 if dist < 5 else 1.5
                p.setBrush(QBrush(col))
                p.drawEllipse(QPointF(sx, sy), radius, radius)
        else:
            p.setPen(QColor(60, 100, 60))
            p.setFont(QFont(T.SANS, 9))
            p.drawText(0, 0, W, H, Qt.AlignCenter, "Lidar verisi bekleniyor…")

        # ── Araç (beyaz daire + ok) ──
        p.setBrush(QBrush(QColor(200, 200, 200)))
        p.setPen(QPen(QColor(255, 255, 255), 1))
        p.drawEllipse(QPointF(cx, cy), 5, 5)
        p.setPen(QPen(QColor(255, 255, 255), 2))
        p.drawLine(cx, cy, cx, cy - 20)
        p.drawLine(cx, cy - 20, cx - 5, cy - 13)
        p.drawLine(cx, cy - 20, cx + 5, cy - 13)

        # ── ZED Engel (Kırmızı Nokta) ──
        if getattr(self, '_zed_obstacle_dist', 999.0) < 10.0:
            dist_px = int(self._zed_obstacle_dist * scale)
            # İleri yön ekranda yukarıdır (cy - dist_px)
            p.setBrush(QBrush(QColor(255, 0, 0)))
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.drawEllipse(QPointF(cx, cy - dist_px), 8, 8)
            p.setFont(QFont("Courier New", 9, QFont.Bold))
            p.setPen(QColor(255, 100, 100))
            p.drawText(cx + 12, cy - dist_px + 4, f"ZED: {self._zed_obstacle_dist:.1f}m")

        # ── Renk skalası (legend) ──
        leg_x, leg_y, leg_w, leg_h = W - 18, 10, 10, H - 60
        for i in range(leg_h):
            t = 1.0 - i / leg_h
            z_val = self.Z_MIN + t * (self.Z_MAX - self.Z_MIN)
            col = self._z_to_color(z_val, self.Z_MIN, self.Z_MAX)
            p.setPen(QPen(col, 1))
            p.drawLine(leg_x, leg_y + i, leg_x + leg_w, leg_y + i)
        p.setPen(QColor(150, 150, 150))
        p.setFont(QFont("Courier New", 6))
        p.drawText(leg_x - 14, leg_y + 4,      f"{self.Z_MAX:+.0f}m")
        p.drawText(leg_x - 14, leg_y + leg_h,  f"{self.Z_MIN:+.0f}m")

        # ── Engel uyarı çerçevesi ──
        if self._obstacle:
            p.setPen(QPen(QColor(255, 40, 40), 3))
            p.setBrush(Qt.NoBrush)
            p.drawRect(3, 3, W - 6, H - 6)
            p.setFont(QFont(T.SANS, 10, QFont.Bold))
            p.setPen(QColor(255, 60, 60))
            p.drawText(0, 6, W, 24, Qt.AlignCenter,
                       f"⚠  ENGEL — {self.ENGEL_MESAFE}m İÇİNDE!")


# ══════════════════════════════════════════════════════
#  LİDAR THREAD — ROS /rslidar_points PointCloud2
# ══════════════════════════════════════════════════════
class LidarThread(QThread):
    """
    ROS master'a bağlanır, /rslidar_points topic'ini subscribe eder ve
    her mesajdan (x, y, z) nokta listesi çıkarıp points sinyali ile gönderir.
    ROS kurulu değilse simülasyon modunda çalışır.
    """
    points  = pyqtSignal(list)   # list[tuple[float,float,float]]  (x,y,z)
    log     = pyqtSignal(str, str)

    def __init__(self):
        super().__init__()
        self._run = True

    def run(self):
        try:
            import rospy
            from sensor_msgs.msg import PointCloud2
            import sensor_msgs.point_cloud2 as pc2

            rospy.init_node("launcher_lidar_listener", anonymous=True, disable_signals=True)
            self.log.emit("Lidar: /rslidar_points bekleniyor…", T.AMBER)

            buf = []
            lock = threading.Lock()

            def _cb(msg):
                pts = []
                try:
                    for pt in pc2.read_points(msg, field_names=("x", "y", "z"),
                                              skip_nans=True):
                        pts.append((float(pt[0]), float(pt[1]), float(pt[2])))
                except Exception:
                    pass
                with lock:
                    buf.clear(); buf.extend(pts)

            rospy.Subscriber("/rslidar_points", PointCloud2, _cb,
                             queue_size=1, buff_size=2**24)
            self.log.emit("Lidar: Subscribe edildi (/rslidar_points)", T.GREEN)

            rate = rospy.Rate(15)
            while self._run and not rospy.is_shutdown():
                with lock:
                    snapshot = list(buf)
                if snapshot:
                    self.points.emit(snapshot)
                rate.sleep()

        except ImportError:
            # ROS yok — sadece sinyal bekleniyor
            self.log.emit("rospy bulunamadı — Lidar sinyal bekleniyor.", T.AMBER)
            import time
            while self._run:
                time.sleep(1.0)

        except Exception as e:
            self.log.emit(f"Lidar hata: {e}", T.RED)

    def stop(self):
        self._run = False
        try:
            import rospy
            rospy.signal_shutdown("launcher kapatıldı")
        except Exception:
            pass


class ZedThread(QThread):
    """
    Açılışta seri numarası ZED_SERIAL_NO olan kameraya doğrudan bağlanır.
    pyzed kurulu değilse veya kamera bulunamazsa sadece log basar, webcam AÇMAZ.
    """
    frame   = pyqtSignal(bytes)   # JPEG bytes
    log     = pyqtSignal(str, str)

    ZED_SERIAL_NO = 14913510

    def __init__(self):
        super().__init__()
        self._run = True

    def run(self):
        import time
        try:
            import pyzed.sl as sl
        except ImportError:
            self.log.emit("pyzed kurulu değil — webcam ile devam ediliyor.", T.AMBER)
            self._run_webcam()
            return

        zed = sl.Camera()

        # Doğru bağlantı yöntemi: InputType üzerinden serial no ile
        input_type = sl.InputType()
        input_type.set_from_serial_number(self.ZED_SERIAL_NO)

        init_params = sl.InitParameters(input_t=input_type)
        init_params.camera_resolution = sl.RESOLUTION.HD720
        init_params.camera_fps = 30
        init_params.coordinate_units = sl.UNIT.METER

        self.log.emit(f"ZED #{self.ZED_SERIAL_NO} bağlanıyor…", T.AMBER)
        err = zed.open(init_params)
        if err != sl.ERROR_CODE.SUCCESS:
            self.log.emit(f"ZED #{self.ZED_SERIAL_NO} açılamadı: {err}", T.RED)
            return

        cam_info = zed.get_camera_information()
        fw = getattr(cam_info, "camera_firmware_version", "N/A")
        if fw == "N/A" and hasattr(cam_info, "camera_configuration"):
            fw = getattr(cam_info.camera_configuration, "firmware_version", "N/A")
            
        self.log.emit(
            f"ZED #{self.ZED_SERIAL_NO} bağlandı ✓  "
            f"(HD720 30fps  FW:{fw})", T.GREEN)

        image_zed = sl.Mat()

        try:
            import cv2
            while self._run:
                if zed.grab() == sl.ERROR_CODE.SUCCESS:
                    zed.retrieve_image(image_zed, sl.VIEW.LEFT)
                    frame = image_zed.get_data()
                    if frame.shape[2] == 4:
                        frame = cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
                    # Sabit 640x360 — widget boyutundan bağımsız
                    disp = cv2.resize(frame, (640, 360))
                    ret, buf = cv2.imencode('.jpg', disp,
                                           [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                    if ret:
                        self.frame.emit(bytes(buf))
                else:
                    time.sleep(0.01)
        except Exception as e:
            self.log.emit(f"ZED okuma hatası: {e}", T.RED)
        finally:
            zed.close()
            self.log.emit("ZED kamera kapatıldı.", T.MUTED)

    def _run_webcam(self):
        """pyzed yoksa standart webcam ile görüntü aktar."""
        import time
        try:
            import cv2
        except ImportError:
            self.log.emit("cv2 de bulunamadı — ZED/webcam devre dışı.", T.RED)
            return

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            self.log.emit("Webcam bulunamadı — ZED devre dışı.", T.RED)
            return

        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_FPS, 30)
        self.log.emit("Webcam açıldı (ZED yokken yedek kaynak).", T.GREEN)

        try:
            while self._run:
                ret, frame = cap.read()
                if not ret:
                    time.sleep(0.05)
                    continue
                disp = cv2.resize(frame, (640, 360))
                ret2, buf = cv2.imencode('.jpg', disp,
                                        [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                if ret2:
                    self.frame.emit(bytes(buf))
                time.sleep(1 / 30)
        except Exception as e:
            self.log.emit(f"Webcam okuma hatası: {e}", T.RED)
        finally:
            cap.release()
            self.log.emit("Webcam kapatıldı.", T.MUTED)

    def stop(self):
        self._run = False


class ProcThread(QThread):
    out  = pyqtSignal(str, str)
    fb   = pyqtSignal(str, str)
    done = pyqtSignal()
    def __init__(self, script, gps, ip, port):
        super().__init__()
        self._script=script; self._gps=gps; self._ip=ip; self._port=port; self._proc=None
    def run(self):
        env=os.environ.copy()
        env.update({"GPS_PORT":self._gps or "/dev/ttyACM0","TCP_IP":self._ip,"TCP_PORT":str(self._port)})
        try:
            self._proc=subprocess.Popen([sys.executable,self._script],
                stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',env=env,bufsize=1)
            for line in self._proc.stdout:
                line=line.rstrip()
                if line.startswith("[FB]"): self.fb.emit(line[4:].strip(), T.AMBER)
                else: self.out.emit(line, T.MUTED)
            self._proc.wait()
        except Exception as e: self.out.emit(str(e), T.RED)
        finally: self.done.emit()
    def stop(self):
        if self._proc and self._proc.poll() is None: self._proc.terminate()


# ══════════════════════════════════════════════════════
#  AI / LLM THREAD'LERİ  —  gaca_ai.py'yi kullanır
# ══════════════════════════════════════════════════════
class AIAskThread(QThread):
    """Ollama'ya tek bir soru sorar, UI'yi donmadan cevap döndürür."""
    cevap = pyqtSignal(str)   # cevap metni
    hata  = pyqtSignal(str)

    def __init__(self, soru: str, kisa: bool = True):
        super().__init__()
        self._soru = soru
        self._kisa = kisa

    def run(self):
        if not GACA_AI_OK:
            self.hata.emit("gaca_ai modülü yüklenemedi")
            return
        try:
            durum = gaca_ai.durum_topla()
            import json as _json
            ctx = _json.dumps(durum, ensure_ascii=False, default=str)

            bilgi = ""
            if durum.get("gps_satir_sayisi", 0) == 0 and "son_imu" not in durum:
                bilgi = "[Bilgi: Henüz GPS/IMU kaydı yok — mevcut durumdan özet üretildi.] "
            if not durum.get("ollama_hazir", False):
                bilgi += "[Ollama kapalı — kural-tabanlı fallback kullanıldı.] "

            # ask_llama Ollama varsa LLM, yoksa fallback kullanır — asla boş dönmez
            cevap = gaca_ai.ask_llama(self._soru, ctx, kisa=self._kisa)

            # Dataset'e her durumda ekle
            etiket = "kullanici_sorgusu" if self._kisa else "serbest_sohbet"
            gaca_ai.dataset_ekle(self._soru, ctx, cevap, etiket=etiket)
            self.cevap.emit((bilgi + cevap) if cevap else "(boş cevap)")
        except Exception as e:
            import traceback as _tb
            self.hata.emit(f"Hata: {e}\n{_tb.format_exc()[:200]}")


class BackgroundDatasetThread(QThread):
    """Arka planda her N saniyede bir telemetri snapshot'ı alıp
    fine-tune dataset'ine (JSONL) yazar. LLM'i otomatik etiketleyici
    olarak kullanır."""
    tick = pyqtSignal(int)   # toplam üretilen örnek sayısı
    log  = pyqtSignal(str, str)

    def __init__(self, periyot: float = 15.0):
        super().__init__()
        self._periyot = periyot
        self._run = True
        self._uretilen = 0

    def run(self):
        if not GACA_AI_OK:
            self.log.emit("[AI] gaca_ai modülü yok — dataset kapalı", T.RED)
            return
        # Başlangıçta mevcut dataset satır sayısını yükle (kalıcı sayaç)
        try:
            self._uretilen = gaca_ai.dataset_satir_sayisi()
            self.tick.emit(self._uretilen)
        except Exception:
            pass

        ollama_ok = gaca_ai.ollama_hazir_mi()
        mod = "Ollama" if ollama_ok else "fallback (Ollama kapalı)"
        self.log.emit(f"[AI] Arka plan dataset aktif ({self._periyot:.0f}sn, mod: {mod})",
                      T.PURPLE)
        import json as _json
        while self._run:
            # periyodu parçalı uyku — hızlı kapanış için
            for _ in range(int(self._periyot * 2)):
                if not self._run: return
                self.msleep(500)
            try:
                durum = gaca_ai.durum_topla()
                ctx = _json.dumps(durum, ensure_ascii=False, default=str)
                soru = "Bu telemetriye bakarak aracın şu anki durumunu tek cümlede özetle."
                cevap = gaca_ai.ask_llama(soru, ctx, kisa=True)

                gps_n = durum.get("gps_satir_sayisi", 0)
                imu_var = "son_imu" in durum
                etiket = "otomatik_telemetri" if (gps_n >= 1 or imu_var) else "bekleme_idle"

                if cevap and gaca_ai.dataset_ekle(soru, ctx, cevap, etiket=etiket):
                    self._uretilen += 1
                    self.tick.emit(self._uretilen)
            except Exception as e:
                self.log.emit(f"[AI bg] {e}", T.RED)

    def stop(self):
        self._run = False


# ══════════════════════════════════════════════════════
#  ANA PENCERE
# ══════════════════════════════════════════════════════
class App(QWidget):
    def __init__(self):
        super().__init__()
        self._gps_port = ""; self._tcp_on = False
        self._tcp_t = self._proc_t = self._gdet = None
        self._mav_t = None
        self._zed_t = None
        self._engel_proc = None   # engel.py subprocess
        self._bev_proc = None     # bev.py subprocess
        self._ai_thread = None           # tek seferlik AI soru thread'i
        self._ai_bg = None               # arka plan dataset thread'i

        # Engel kayıt durumu
        # _engel_son_lat/lon : aynı engelin spam'ini önlemek için son işaretlenen GPS
        # _engel_son_ts      : son işaret zamanı (saniye)
        # ENGEL_DEBOUNCE_M   : bu kadar metre uzaklaşılmadan / saniye geçmeden yeni engel sayılmaz
        self._engel_son_lat = None
        self._engel_son_lon = None
        self._engel_son_ts  = 0.0
        self.ENGEL_DEBOUNCE_M  = 2.0    # metre
        self.ENGEL_DEBOUNCE_S  = 5.0    # saniye
        self._engel_log_path   = None   # ilk engel anında oluşturulur

        self.setWindowTitle("Araç Kontrol Paneli")
        self.setMinimumSize(1280, 780)
        self.setStyleSheet(f"""
            QWidget     {{ background:{T.BG0}; color:{T.TEXT}; font-family:{T.SANS}; }}
            QLabel      {{ color:{T.TEXT}; }}
            QComboBox   {{ background:{T.BG2}; color:{T.TEXT}; border:1px solid {T.LINE};
                           border-radius:4px; padding:2px 6px; font-size:11px; }}
            QComboBox::drop-down {{ border:none; }}
            QComboBox QAbstractItemView {{ background:{T.BG2}; color:{T.TEXT};
                selection-background-color:{T.BG3}; border:1px solid {T.LINE}; }}
            QScrollBar:vertical {{ width:4px; background:{T.BG0}; }}
            QScrollBar::handle:vertical {{ background:{T.DIM}; border-radius:2px; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
        """)
        self._build()
        self._detect_gps()

    # ──────────────────────────────────────────────────
    def _build(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(10,10,10,10)
        root.setSpacing(8)

        # ══ SOL SÜTUN ══
        L = QVBoxLayout(); L.setSpacing(7)
        root.addLayout(L, 3)

        # Başlık
        title = QLabel("ARAÇ KONTROL")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(f"color:{T.TEXT}; font-size:13px; font-weight:bold; letter-spacing:2px;")
        L.addWidget(title)
        L.addWidget(hdiv())

        # GPS satırı
        gr = QHBoxLayout(); gr.setSpacing(5)
        gr.addWidget(self._muted("GPS"))
        self.gps_cb = QComboBox(); self.gps_cb.setMinimumWidth(130)
        self._fill_ports(); gr.addWidget(self.gps_cb)
        self.det_btn = CtrlBtn("Bul", T.GREEN)
        self.det_btn.clicked.connect(self._detect_gps); gr.addWidget(self.det_btn)
        gr.addStretch()
        self.gps_dot = Dot(); gr.addWidget(self.gps_dot)
        L.addLayout(gr)

        # TCP satırı
        tr = QHBoxLayout(); tr.setSpacing(5)
        tr.addWidget(self._muted("TCP"))
        self.ip_cb = QComboBox(); self.ip_cb.setEditable(True); self.ip_cb.setMinimumWidth(140)
        self.ip_cb.addItems(["192.168.1.126","192.168.1.213"]); tr.addWidget(self.ip_cb)
        self.port_cb = QComboBox(); self.port_cb.setEditable(True); self.port_cb.setFixedWidth(65)
        self.port_cb.addItem("12345"); tr.addWidget(self.port_cb)
        tr.addStretch()
        self.tcp_btn = CtrlBtn("Bağlan", T.BLUE)
        self.tcp_btn.clicked.connect(self._toggle_tcp); tr.addWidget(self.tcp_btn)
        self.tcp_dot = Dot(); tr.addWidget(self.tcp_dot)
        L.addLayout(tr)
        L.addWidget(hdiv())

        # Mod butonları (2+1)
        row1 = QHBoxLayout(); row1.setSpacing(6)
        self.btn_rec  = ModeBtn("KAYIT MODU",    "ikili.py · GPS kayıt + GPKG", T.GREEN)
        self.btn_auto = ModeBtn("OTONOM SÜRÜŞ",  "main.py · Waypoint + direksiyon", T.BLUE)
        self.btn_rec.clicked.connect(lambda: self._run("ikili.py"))
        self.btn_auto.clicked.connect(lambda: self._run("main.py"))
        row1.addWidget(self.btn_rec); row1.addWidget(self.btn_auto)
        L.addLayout(row1)

        row2 = QHBoxLayout(); row2.setSpacing(6)
        self.btn_zed  = ModeBtn("ZED VİDEO",    "zed_record.py · Kamera kaydı", T.AMBER)
        self.btn_zed.clicked.connect(lambda: self._run("zed_record.py"))
        row2.addWidget(self.btn_zed)
        self.stop_btn = QPushButton("■  DURDUR")
        self.stop_btn.setEnabled(False); self.stop_btn.setFixedHeight(62)
        self.stop_btn.setStyleSheet(f"""
            QPushButton {{ background:{T.RED}15; color:{T.RED}; border:1px solid {T.RED}50;
                border-radius:6px; font-size:12px; font-weight:bold; font-family:{T.SANS}; }}
            QPushButton:hover   {{ background:{T.RED}28; border-color:{T.RED}aa; }}
            QPushButton:pressed {{ background:{T.RED}40; }}
            QPushButton:disabled{{ color:{T.DIM}; border-color:{T.LINE}; background:{T.BG1}; }}
        """)
        self.stop_btn.clicked.connect(self._stop)
        row2.addWidget(self.stop_btn)
        L.addLayout(row2)
        L.addWidget(hdiv())

        # 360 Çevre Görüş — Sol + Sağ webcam yan yana panorama
        bev_hdr = QHBoxLayout()
        bev_hdr.addWidget(sec_label("360° ÇEVRE GÖRÜŞÜ (SOL / SAĞ KAMERA)"))
        bev_hdr.addStretch()
        L.addLayout(bev_hdr)

        self.bev_view = BevView()
        self.bev_view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        L.addWidget(self.bev_view, 1)
        L.addWidget(hdiv())

        # Log
        log_hdr = QHBoxLayout()
        log_hdr.addWidget(sec_label("SİSTEM LOG"))
        log_hdr.addStretch()
        log_hdr.addWidget(sec_label("ARAÇ FB"))
        L.addLayout(log_hdr)
        lr = QHBoxLayout(); lr.setSpacing(6)
        self.sys_log = LogBox(100); self.fb_log = LogBox(100)
        lr.addWidget(self.sys_log); lr.addWidget(self.fb_log)
        L.addLayout(lr)

        self.status_bar = QLabel("Hazır")
        self.status_bar.setStyleSheet(f"color:{T.MUTED}; font-size:10px;")
        self.status_bar.setAlignment(Qt.AlignRight)
        L.addWidget(self.status_bar)

        # ══ ORTA SÜTUN — GPS / RTK ══
        root.addWidget(vdiv())
        M = QVBoxLayout(); M.setSpacing(6)
        root.addLayout(M, 3)

        # Başlık + durum
        mh = QHBoxLayout()
        mh.addWidget(sec_label("GPS / RTK"))
        mh.addStretch()
        self.gps_status = Dot()
        mh.addWidget(self.gps_status)
        M.addLayout(mh)
        M.addWidget(hdiv())

        # Konum kartları
        M.addWidget(sec_label("KONUM"))
        g1 = QGridLayout(); g1.setSpacing(4)
        self.c_lat  = Card("Enlem"); self.c_lon = Card("Boylam")
        self.c_alt  = Card("İrtifa (m)"); self.c_spd = Card("Hız (m/s)")
        self.c_sats = Card("Uydu"); self.c_hdop = Card("HDOP")
        g1.addWidget(self.c_lat,  0,0,1,2); g1.addWidget(self.c_lon,  1,0,1,2)
        g1.addWidget(self.c_alt,  2,0);     g1.addWidget(self.c_spd,  2,1)
        g1.addWidget(self.c_sats, 3,0);     g1.addWidget(self.c_hdop, 3,1)
        M.addLayout(g1)
        M.addWidget(hdiv())

        # RTK kartları
        M.addWidget(sec_label("RTK DÜZELTME"))
        g2 = QGridLayout(); g2.setSpacing(4)
        self.c_fix  = Card("Fix Tipi"); self.c_herr = Card("Yatay Hata (m)")
        self.c_verr = Card("Dikey Hata (m)"); self.c_vdop = Card("VDOP")
        g2.addWidget(self.c_fix,  0,0,1,2)
        g2.addWidget(self.c_herr, 1,0); g2.addWidget(self.c_verr, 1,1)
        g2.addWidget(self.c_vdop, 2,0)
        M.addLayout(g2)
        M.addWidget(hdiv())

        # Pusula + attitude
        M.addWidget(sec_label("YÖN / ATTITUDE"))
        ca = QHBoxLayout(); ca.setSpacing(8)
        self.compass = Compass(); ca.addWidget(self.compass)
        g4 = QGridLayout(); g4.setSpacing(4)
        self.c_hdg=Card("Heading °"); self.c_pitch=Card("Pitch °"); self.c_roll=Card("Roll °")
        g4.addWidget(self.c_hdg,  0,0,1,2)
        g4.addWidget(self.c_pitch,1,0); g4.addWidget(self.c_roll,1,1)
        ca.addLayout(g4)
        M.addLayout(ca)
        M.addWidget(hdiv())

        # Veri kaydet butonu
        self.save_btn = CtrlBtn("▼  VERİ KAYDI (.txt)", T.GREEN, 30)
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save_txt)
        M.addWidget(self.save_btn)
        self.save_lbl = QLabel("")
        self.save_lbl.setStyleSheet(f"color:{T.MUTED}; font-size:9px;")
        self.save_lbl.setAlignment(Qt.AlignCenter)
        M.addWidget(self.save_lbl)
        
        # ZED Kamera — Orta Sütuna, SABİT yükseklik (büyümez)
        M.addWidget(sec_label(f"ZED KAMERASl  #{ZedThread.ZED_SERIAL_NO}"))
        self.zed = QLabel(f"ZED #{ZedThread.ZED_SERIAL_NO}\nBağlanıyor…")
        self.zed.setAlignment(Qt.AlignCenter)
        self.zed.setFixedHeight(180)           # sabit — asla büyümez
        self.zed.setMinimumWidth(240)
        self.zed.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.zed.setStyleSheet(
            f"background:{T.BG1}; color:{T.MUTED}; border:1px solid {T.LINE}; border-radius:4px;")
        M.addWidget(self.zed)

        # Engel Analizi kontrol satırı
        engel_row = QHBoxLayout(); engel_row.setSpacing(6)

        engel_lbl = QLabel("Engel Mesafesi:")
        engel_lbl.setStyleSheet(f"color:{T.MUTED}; font-size:10px;")
        engel_row.addWidget(engel_lbl)

        self.engel_spin = QDoubleSpinBox()
        self.engel_spin.setRange(0.5, 20.0)
        self.engel_spin.setSingleStep(0.5)
        self.engel_spin.setValue(4.0)
        self.engel_spin.setSuffix(" m")
        self.engel_spin.setFixedWidth(80)
        self.engel_spin.setStyleSheet(f"""
            QDoubleSpinBox {{ background:{T.BG2}; color:{T.TEXT};
                border:1px solid {T.LINE}; border-radius:4px; padding:2px 4px; font-size:11px; }}
            QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width:16px; }}
        """)
        self.engel_spin.valueChanged.connect(self._on_engel_mesafe_changed)
        engel_row.addWidget(self.engel_spin)

        engel_row.addStretch()

        self.engel_btn = CtrlBtn("▶ Engel Analizi", T.TEAL, 28)
        self.engel_btn.setCheckable(True)
        self.engel_btn.toggled.connect(self._toggle_engel)
        engel_row.addWidget(self.engel_btn)

        self.engel_dot = Dot("Hazır", T.MUTED)
        engel_row.addWidget(self.engel_dot)

        M.addLayout(engel_row)

        # ══ HARİTA — ZED ve engel kontrolü altındaki boş alana yerleşir ══
        M.addWidget(hdiv())
        map_hdr = QHBoxLayout()
        map_hdr.addWidget(sec_label("HARİTA  (konum.gpkg)"))
        map_hdr.addStretch()

        # Araca kilitlenme butonu — basınca harita araç merkezli yakın görünüme,
        # tekrar basınca eski sabit görünüme döner.
        self.lock_btn = QPushButton("🔓 Araca Kilitlen")
        self.lock_btn.setCheckable(True)
        self.lock_btn.setFixedHeight(22)
        self.lock_btn.setCursor(Qt.PointingHandCursor)
        self.lock_btn.setStyleSheet(f"""
            QPushButton {{
                background:{T.BG2}; color:{T.TEXT};
                border:1px solid {T.LINE}; border-radius:3px;
                padding:0 10px; font-size:10px;
            }}
            QPushButton:hover  {{ background:{T.BG3}; }}
            QPushButton:checked {{
                background:#1a3a1a; color:{T.GREEN};
                border:1px solid {T.GREEN};
            }}
        """)
        self.lock_btn.clicked.connect(self._toggle_map_lock)
        map_hdr.addWidget(self.lock_btn)

        M.addLayout(map_hdr)

        self.map_view = MapView()
        # Harita dosyalarını birden fazla yolda ara — projedeki düzene göre
        _BASE = os.path.dirname(os.path.abspath(__file__))
        _candidates = [
            os.path.join(_BASE, "QGIS"),        # İLK OLARAK KULLANICININ İSTEDİĞİ KLASÖR
            _BASE,                              # launcher.py ile aynı klasör
            os.path.join(_BASE, "qgis"),
            os.path.join(_BASE, "harita"),
            os.path.join(_BASE, "Kayitli-Veri"),
            os.path.dirname(_BASE),             # bir üst klasör
            os.path.join(os.path.dirname(_BASE), "QGIS"),
            "/home/lagaca/Desktop/kod-ama-guzel-kod/rtk/QGIS" # Tam yol garantisi
        ]

        def _bul(isim):
            for d in _candidates:
                p = os.path.join(d, isim)
                if os.path.exists(p):
                    return p
            return None

        gpkg_p   = _bul("konum.gpkg")
        rotacsv_p = None  # rota artık kullanılmıyor
        loaded = self.map_view.load(gpkg_path=gpkg_p, route_csv_path=rotacsv_p)
        if loaded:
            import datetime as _dt
            try:
                mtime = _dt.datetime.fromtimestamp(os.path.getmtime(gpkg_p))
                mt_str = mtime.strftime("%Y-%m-%d %H:%M")
            except Exception:
                mt_str = "?"
            QTimer.singleShot(100, lambda:
                self.sys_log.log(
                    f"Harita: {len(self.map_view._points)} nokta  |  "
                    f"{gpkg_p}  |  son guncelleme: {mt_str}", T.PURPLE))
        else:
            tried = "\n  ".join(_candidates)
            QTimer.singleShot(100, lambda:
                self.sys_log.log(
                    f"konum.gpkg bulunamadi. Aranan klasorler:\n  {tried}", T.AMBER))
        # Tıklayınca toast göster
        self.map_view.coord_copied.connect(self._on_map_copied)
        M.addWidget(self.map_view, 1)

        # Geçmiş engel kayıtları (engel_log.csv) varsa yükle ve haritada göster
        try:
            engel_csv = os.path.join(_BASE, "Kayitli-Veri", "engel_log.csv")
            if os.path.exists(engel_csv):
                n = self.map_view.load_obstacles_from_csv(engel_csv)
                if n > 0:
                    QTimer.singleShot(150, lambda: self.sys_log.log(
                        f"Geçmiş engel kayıtları: {n} işaret yüklendi (engel_log.csv)",
                        T.AMBER))
        except Exception:
            pass

        # ══ SAĞ SÜTUN — Grafikler + IMU + ZED ══
        root.addWidget(vdiv())
        R = QVBoxLayout(); R.setSpacing(6)
        root.addLayout(R, 4)

        R.addWidget(sec_label("CANLI TELEMETRİ"))
        cg = QGridLayout(); cg.setSpacing(5)
        self.ch_pitch = Chart("Pitch °",   "°", T.PINK)
        self.ch_roll  = Chart("Roll °",    "°", T.AMBER)
        self.ch_spd   = Chart("Hız m/s",   " m/s", T.BLUE)
        self.ch_alt   = Chart("Rakım m",   " m",   T.TEAL)
        cg.addWidget(self.ch_pitch, 0,0); cg.addWidget(self.ch_roll,  0,1)
        cg.addWidget(self.ch_spd,   1,0); cg.addWidget(self.ch_alt,   1,1)
        R.addLayout(cg, 3)
        R.addWidget(hdiv())
        
        # AI LLM Chat Log Screen
        ai_hdr = QHBoxLayout()
        ai_hdr.addWidget(sec_label("AI CO-PILOT AĞI (LLM)"))
        ai_hdr.addStretch()
        self.ai_dataset_lbl = QLabel("dataset: 0")
        self.ai_dataset_lbl.setStyleSheet(f"color:{T.MUTED}; font-size:9px; letter-spacing:1px;")
        ai_hdr.addWidget(self.ai_dataset_lbl)
        R.addLayout(ai_hdr)

        self.ai_log = LogBox(0) # esnek yükseklik
        self.ai_log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.ai_log.setStyleSheet(f"""
            QTextEdit {{ background:{T.BG1}; color:{T.PURPLE};
                border:1px solid {T.LINE}; border-radius:4px;
                padding:8px; font-family:{T.SANS}; font-size:11px; }}
            QScrollBar:vertical {{ width:4px; background:{T.BG0}; }}
            QScrollBar::handle:vertical {{ background:{T.DIM}; border-radius:2px; }}
        """)
        if GACA_AI_OK:
            self.ai_log.log("Sistem hazır. Soru yaz veya 'Kısa Durum' butonuna bas.", T.MUTED)
        else:
            self.ai_log.log(f"gaca_ai modülü yüklenemedi: {_gaca_ai_err}", T.RED)
        R.addWidget(self.ai_log, 2)

        # AI input satırı — soru kutusu + Sor + Kısa Durum butonları
        ai_row = QHBoxLayout(); ai_row.setSpacing(5)
        self.ai_input = QLineEdit()
        self.ai_input.setPlaceholderText("Okbi, sor...  (örn: 'araç nerede duraksadı?')")
        self.ai_input.setFixedHeight(28)
        self.ai_input.setStyleSheet(f"""
            QLineEdit {{ background:{T.BG2}; color:{T.TEXT};
                border:1px solid {T.LINE}; border-radius:4px;
                padding:2px 8px; font-family:{T.SANS}; font-size:11px; }}
            QLineEdit:focus {{ border-color:{T.PURPLE}70; }}
        """)
        self.ai_input.returnPressed.connect(self._ai_ask)
        ai_row.addWidget(self.ai_input, 1)

        self.ai_ask_btn = CtrlBtn("Sor", T.PURPLE, 28)
        self.ai_ask_btn.clicked.connect(self._ai_ask)
        ai_row.addWidget(self.ai_ask_btn)

        self.ai_quick_btn = CtrlBtn("Kısa Durum", T.BLUE, 28)
        self.ai_quick_btn.clicked.connect(self._ai_quick)
        ai_row.addWidget(self.ai_quick_btn)

        R.addLayout(ai_row)

        R.addWidget(hdiv())

        # IMU tablosu
        self.imu = ImuTable()
        self.imu.imu_sig.connect(self._on_imu)
        R.addWidget(self.imu, 1)

        # ZED kamera thread — açılışta #14913510 kameraya otomatik bağlanır
        self._zed_t = ZedThread()
        self._zed_t.frame.connect(self._on_zed_raw)
        self._zed_t.log.connect(self.sys_log.log)
        self._zed_t.start()

        # engel.py UDP stream listener
        self._udp_cam_t = UdpThread(12346)
        self._udp_cam_t.frame.connect(self._on_zed_engel)
        self._udp_cam_t.start()

        self._udp_dist_t = UdpThread(12347)
        self._udp_dist_t.frame.connect(self._on_zed_dist)
        self._udp_dist_t.start()

        # bev.py UDP stream listener (sol+sağ ZED panorama)
        self._udp_bev_img_t = UdpThread(12348)
        self._udp_bev_img_t.frame.connect(self._on_bev_frame)
        self._udp_bev_img_t.start()

        self._udp_bev_dist_t = UdpThread(12349)
        self._udp_bev_dist_t.frame.connect(self._on_bev_dist)
        self._udp_bev_dist_t.start()

        # engel.py — uygulama açılışında otomatik olarak ayrı pencerede başlar
        QTimer.singleShot(1500, self._engel_auto_start)

        # bev.py (sol+sağ webcam) — engel.py'den 1sn sonra başlat
        QTimer.singleShot(2500, self._bev_auto_start)

        # Toast (harita kopyalama bildirimi vb.)
        self._toast = Toast(self)

        # AI arka plan dataset üreteci — her 15sn'de otomatik örnek toplar
        if GACA_AI_OK:
            self._ai_bg = BackgroundDatasetThread(periyot=15.0)
            self._ai_bg.tick.connect(lambda n: self.ai_dataset_lbl.setText(f"dataset: {n}"))
            self._ai_bg.log.connect(self.ai_log.log)
            self._ai_bg.start()

    # ──────────────────────────────────────────────────
    def _muted(self, t):
        l = QLabel(t); l.setStyleSheet(f"color:{T.MUTED}; font-size:11px;"); return l

    def _fill_ports(self):
        self.gps_cb.clear(); seen=set()
        for p in serial.tools.list_ports.comports():
            seen.add(p.device); self.gps_cb.addItem(p.device)
        for g in glob.glob("/dev/ttyACM*")+glob.glob("/dev/ttyUSB*"):
            if g not in seen: self.gps_cb.addItem(g)
        if self.gps_cb.count()==0: self.gps_cb.addItem("/dev/ttyACM0")

    def _set_btns(self, enabled):
        for b in [self.btn_rec, self.btn_auto, self.btn_zed]: b.setEnabled(enabled)
        self.stop_btn.setEnabled(not enabled)

    # ── GPS ───────────────────────────────────────────
    def _detect_gps(self):
        self.det_btn.setEnabled(False)
        self.gps_dot.update("Taranıyor…", T.AMBER)
        self._fill_ports()
        self._gdet = GpsDetect()
        self._gdet.found.connect(self._on_gps)
        self._gdet.log.connect(self.sys_log.log)
        self._gdet.start()

    def _on_gps(self, port):
        self.det_btn.setEnabled(True)
        if port:
            self._gps_port = port
            idx = self.gps_cb.findText(port)
            if idx>=0: self.gps_cb.setCurrentIndex(idx)
            else: self.gps_cb.insertItem(0,port); self.gps_cb.setCurrentIndex(0)
            self.gps_dot.update(port, T.GREEN)
            self._start_mav(port)
        else:
            self.gps_dot.update("Bulunamadı", T.RED)

    def _start_mav(self, port):
        if self._mav_t: self._mav_t.stop()
        self.gps_status.update("Bağlanıyor…", T.AMBER)
        self._mav_t = MavThread(port)
        self._mav_t.data.connect(self._on_gps_data)
        self._mav_t.log.connect(self.sys_log.log)
        self._mav_t.start()

    def _on_gps_data(self, d):
        self._last_gps = d
        
        # --- ARKA PLAN SÜREKLİ GPS KAYDI ---
        if not hasattr(self, '_bg_gps_file') or self._bg_gps_file is None:
            now = datetime.datetime.now()
            fname = now.strftime("surekli_gps_kayit_%Y%m%d_%H%M%S.csv")
            path = kayit_yolu(fname)
            try:
                self._bg_gps_file = open(path, "a", encoding="utf-8")
                self._bg_gps_file.write("Tarih,Saat,Enlem,Boylam,Pusula(Heading),Pitch,Roll,Yaw,Ax,Ay,Az\n")
                self.sys_log.log(f"Arka plan GPS kaydi: {os.path.basename(path)}", T.TEAL)
            except Exception as e:
                self.sys_log.log(f"Arka plan GPS kaydi baslatilamadi: {e}", T.RED)
                self._bg_gps_file = False

        if getattr(self, '_bg_gps_file', False):
            try:
                n = datetime.datetime.now()
                d_str = n.strftime("%Y-%m-%d")
                t_str = n.strftime("%H:%M:%S.%f")[:-3]
                lat = d.get('lat', 0.0)
                lon = d.get('lon', 0.0)
                hdg = d.get('hdg', 0.0)
                p = d.get('pitch', 0.0)
                r = d.get('roll', 0.0)
                y = d.get('yaw', 0.0)
                ax = d.get('ax', 0.0)
                ay = d.get('ay', 0.0)
                az = d.get('az', 0.0)
                self._bg_gps_file.write(f"{d_str},{t_str},{lat:.7f},{lon:.7f},{hdg:.1f},{p:.2f},{r:.2f},{y:.2f},{ax:.3f},{ay:.3f},{az:.3f}\n")
                self._bg_gps_file.flush()
            except Exception:
                pass
        # -----------------------------------

        fix_lbl, fix_col = T.fix(d.get("fix_type",0))
        sats = d.get("sats",0)
        self.gps_status.update(
            f"{fix_lbl} · {sats} uydu" if sats else "Sinyal yok",
            fix_col if sats else T.RED)

        self.c_lat.set(f"{d['lat']:.7f}"); self.c_lon.set(f"{d['lon']:.7f}")
        self.c_alt.set(f"{d['alt']:.2f}"); self.c_spd.set(f"{d['spd']:.2f}")
        self.c_sats.set(str(sats))

        # Harita üzerinde araç anlık konumu (kırmızı nokta)
        if hasattr(self, 'map_view'):
            try:
                self.map_view.update_vehicle(
                    float(d['lat']), float(d['lon']),
                    float(d.get('hdg', 0.0)))
            except Exception:
                pass
        hdop=d.get("hdop",0)
        self.c_hdop.set(f"{hdop:.2f}", T.GREEN if hdop<1.5 else T.AMBER if hdop<3 else T.RED)
        self.c_fix.set(fix_lbl, fix_col)
        herr=d.get("herr",0); verr=d.get("verr",0)
        self.c_herr.set(f"{herr:.3f}", T.GREEN if herr<0.05 else T.AMBER if herr<1 else T.RED)
        self.c_verr.set(f"{verr:.3f}")
        self.c_vdop.set(f"{d.get('vdop',0):.2f}")

        hdg=d.get("hdg",0)
        pitch=d.get("pitch",0)
        roll=d.get("roll",0)
        self.compass.set(pitch, roll); self.c_hdg.set(f"{hdg:.1f}")
        self.c_pitch.set(f"{pitch:.1f}")
        self.c_roll.set(f"{roll:.1f}")

        # --- IMU TABLE GÜNCELLEMESİ (MavLink) ---
        imu_str = f"IMU: R:{d.get('roll',0):.2f} P:{d.get('pitch',0):.2f} Y:{d.get('yaw',0):.2f} AX:{d.get('ax',0):.2f} AY:{d.get('ay',0):.2f} AZ:{d.get('az',0):.2f}"
        self.imu.parse(imu_str)
        # ----------------------------------------

        self.ch_spd.push(d["spd"]); self.ch_alt.push(d["alt"])
        self.save_btn.setEnabled(True)

    def _on_imu(self, pitch, roll):
        self.ch_pitch.push(pitch); self.ch_roll.push(roll)

    # ── TCP ───────────────────────────────────────────
    def _toggle_tcp(self):
        if self._tcp_on:
            if self._tcp_t: self._tcp_t.stop(); self._tcp_t=None
            self._tcp_on=False; self.tcp_btn.setText("Bağlan")
            self.tcp_dot.update("Bağlı Değil", T.MUTED)
            self.sys_log.log("TCP kesildi.", T.RED)
        else:
            ip=self.ip_cb.currentText().strip()
            port=int(self.port_cb.currentText().strip() or 12345)
            self.tcp_btn.setEnabled(False)
            self.tcp_dot.update("Bağlanıyor…", T.AMBER)
            self._tcp_t=TcpThread(ip,port)
            self._tcp_t.status.connect(self._on_tcp)
            self._tcp_t.start()

    def _on_tcp(self, ok, msg):
        self.tcp_btn.setEnabled(True)
        if ok:
            self._tcp_on=True; self.tcp_btn.setText("Kes")
            self.tcp_dot.update("Bağlı", T.GREEN)
        else:
            self.tcp_dot.update("Başarısız", T.RED)
        self.sys_log.log(msg, T.GREEN if ok else T.RED)

    # ── Script ───────────────────────────────────────
    def _run(self, script):
        if self._proc_t and self._proc_t.isRunning():
            self.sys_log.log("Önce durdurun!", T.RED); return
        gps=self.gps_cb.currentText() or self._gps_port or "/dev/ttyACM0"
        ip=self.ip_cb.currentText().strip()
        port=int(self.port_cb.currentText().strip() or 12345)
        self.sys_log.log(f"▶ {script}  GPS:{gps}", T.BLUE)
        self._set_btns(False); self.status_bar.setText(f"Çalışıyor: {script}")

        wait_time = 0

        if script == "zed_record.py":
            if hasattr(self, 'engel_btn') and self.engel_btn.isChecked():
                self.sys_log.log("Önce Engel Analizini durdurun!", T.RED)
                self._set_btns(True); self.status_bar.setText("Hazır")
                return
            if self._zed_t and self._zed_t.isRunning():
                self.sys_log.log("ZED kamera serbest bırakılıyor (kayıt için)…", T.AMBER)
                self._zed_t.stop()
                self._zed_t.wait(3000)
                self._zed_t = None
                wait_time = max(wait_time, 600)

        if script in ["ikili.py", "main.py"] and self._mav_t and self._mav_t.isRunning():
            self.sys_log.log("GPS portu serbest bırakılıyor…", T.AMBER)
            self._mav_t.stop()
            self._mav_t.wait(3000)
            self._mav_t = None
            wait_time = max(wait_time, 600)

        if wait_time > 0:
            QTimer.singleShot(wait_time, lambda: self._do_run(script, gps, ip, port))
        else:
            self._do_run(script, gps, ip, port)

    def _do_run(self, script, gps, ip, port):
        self._proc_t=ProcThread(script,gps,ip,port)
        self._proc_t.out.connect(self.sys_log.log)
        self._proc_t.fb.connect(self.fb_log.log)
        # self._proc_t.fb.connect(lambda m,_: self.imu.parse(m))  # IMU artık MAVLink üzerinden
        self._proc_t.done.connect(self._on_done)
        self._proc_t.start()

    def _stop(self):
        if self._proc_t: self._proc_t.stop(); self.sys_log.log("Durduruldu.", T.AMBER)

    def _on_done(self):
        self._set_btns(True); self.status_bar.setText("Hazır")
        self.sys_log.log("Tamamlandı.", T.GREEN)
        
        if not self._mav_t or not self._mav_t.isRunning():
            gps = self.gps_cb.currentText() or self._gps_port or "/dev/ttyACM0"
            self.sys_log.log("GPS bağlantısı arayüz için yeniden kuruluyor…", T.AMBER)
            self._start_mav(gps)

    # ── Veri kaydet ──────────────────────────────────
    def _save_txt(self):
        d = getattr(self, "_last_gps", None)
        if not d: return
        now = datetime.datetime.now()
        fix_lbl, _ = T.fix(d.get("fix_type",0))
        fname = now.strftime("gps_kayit_%Y%m%d_%H%M%S.txt")
        path  = kayit_yolu(fname)
        lines=[
            "="*52, "  GPS / RTK VERİ KAYDI",
            f"  Tarih  : {now.strftime('%d.%m.%Y')}",
            f"  Saat   : {now.strftime('%H:%M:%S')}",
            "="*52, "",
            "[KONUM]",
            f"  Enlem        : {d['lat']:.7f}°",
            f"  Boylam       : {d['lon']:.7f}°",
            f"  İrtifa       : {d['alt']:.2f} m",
            f"  Hız          : {d['spd']:.2f} m/s",
            "", "[GPS KALİTESİ]",
            f"  Uydu         : {d.get('sats','—')}",
            f"  Fix          : {fix_lbl}",
            f"  HDOP         : {d.get('hdop',0):.2f}",
            f"  VDOP         : {d.get('vdop',0):.2f}",
            "", "[RTK HATA]",
            f"  Yatay        : {d.get('herr',0):.3f} m",
            f"  Dikey        : {d.get('verr',0):.3f} m",
            "", "[ATTITUDE]",
            f"  Heading      : {d.get('hdg',0):.1f}°",
            f"  Pitch        : {d.get('pitch',0):.1f}°",
            f"  Roll         : {d.get('roll',0):.1f}°",
            "", "="*52,
        ]
        try:
            with open(path,"w",encoding="utf-8") as f: f.write("\n".join(lines))
            self.save_lbl.setText(f"✓ {fname}")
            self.save_lbl.setStyleSheet(f"color:{T.GREEN}; font-size:9px;")
            self.sys_log.log(f"Kaydedildi → {path}", T.GREEN)
        except Exception as e:
            self.save_lbl.setText("Kayıt hatası!")
            self.save_lbl.setStyleSheet(f"color:{T.RED}; font-size:9px;")
        QTimer.singleShot(5000, lambda: self.save_lbl.setText(""))

    # ── UDP kareler ───────────────────────────────────
    def _engel_auto_start(self):
        """Uygulama açıldıktan 1.5sn sonra engel.py'yi otomatik başlatır."""
        # ZedThread kamerayı bırakmazsa engel.py bağlanamaz — önce durdur
        if self._zed_t and self._zed_t.isRunning():
            self.sys_log.log("ZED kamera serbest bırakılıyor (oto-engel)…", T.AMBER)
            self._zed_t.stop()
            self._zed_t.wait(3000)
            self._zed_t = None
        self._do_start_engel()

    def _bev_auto_start(self):
        """Uygulama açılırken bev.py'yi (sol+sağ webcam panorama) başlatır."""
        if self._bev_proc and self._bev_proc.poll() is None:
            return  # zaten çalışıyor
        bev_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bev.py")
        if not os.path.exists(bev_path):
            self.sys_log.log("bev.py bulunamadı — BEV devre dışı.", T.AMBER)
            return
        try:
            self._bev_proc = subprocess.Popen(
                [sys.executable, bev_path],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self.sys_log.log(
                "bev.py başlatıldı — sol /dev/video0 + sağ /dev/video6 (webcam)",
                T.PURPLE)
        except Exception as ex:
            self.sys_log.log(f"bev.py başlatılamadı: {ex}", T.RED)

    def _stop_bev_proc(self):
        """Çalışan bev.py sürecini sonlandırır."""
        if self._bev_proc and self._bev_proc.poll() is None:
            self._bev_proc.terminate()
            try:
                self._bev_proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self._bev_proc.kill()
            self._bev_proc = None
        # Arka planda takılı kalmış olabilir — temizle
        os.system("pkill -9 -f bev.py")

    def _start_engel_proc(self):
        """Butondan tetiklenir: ZedThread'i kapat, 800ms bekle, engel.py başlat."""
        # ZedThread zaten durmuşsa direkt başlat
        if self._zed_t is None or not self._zed_t.isRunning():
            self._do_start_engel()
            return
        # ZedThread çalışıyorsa önce durdur, GUI'yi bloklamadan bekle
        self.sys_log.log("ZED kamera serbest bırakılıyor…", T.AMBER)
        self.engel_btn.setEnabled(False)
        self._zed_t.stop()
        self._zed_t.wait(3000)
        self._zed_t = None
        # 600ms bekle — kamera tamamen kapansın
        QTimer.singleShot(600, self._do_start_engel)

    def _do_start_engel(self):
        """Gerçek engel.py başlatma — ZedThread kapalı olmalı."""
        self.engel_btn.setEnabled(True)
        mesafe = self.engel_spin.value()
        engel_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "engel.py")
        if not os.path.exists(engel_path):
            self.sys_log.log("engel.py bulunamadı!", T.RED)
            self.engel_btn.setChecked(False)
            return
        try:
            self._engel_proc = subprocess.Popen(
                [sys.executable, engel_path, str(mesafe)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            self.engel_dot.update("Çalışıyor", T.GREEN)
            self.engel_btn.setText("■ Engel Analizi")
            self.engel_btn.setChecked(True)
            self.sys_log.log(f"engel.py başlatıldı (eşik: {mesafe:.1f}m)", T.TEAL)
        except Exception as ex:
            self.sys_log.log(f"engel.py başlatılamadı: {ex}", T.RED)
            self.engel_btn.setChecked(False)

    def _stop_engel_proc(self):
        """Çalışan engel.py sürecini sonlandırır."""
        if self._engel_proc and self._engel_proc.poll() is None:
            self._engel_proc.terminate()
            try:
                self._engel_proc.wait(timeout=1)
            except:
                self._engel_proc.kill()
            self._engel_proc = None
            
        # Eğer arka planda takılı kalan engel.py varsa işletim sisteminden zorla temizle
        os.system("pkill -9 -f engel.py")

        self.engel_dot.update("Durduruldu", T.MUTED)
        self.engel_btn.setText("▶ Engel Analizi")
        self.engel_btn.setChecked(False)
        self.sys_log.log("engel.py durduruldu.", T.AMBER)
        
        # Donanımsal olarak ZED kamerasının boşa çıkması için 1 saniye bekle ve başlat
        self.sys_log.log("Kamera donanımının serbest kalması bekleniyor...", T.DIM)
        QTimer.singleShot(1000, self._restart_zed)

    def _restart_zed(self):
        """ZedThread'i sıfırdan başlatır (engel durduğunda çağrılır)."""
        if self._zed_t and self._zed_t.isRunning():
            return  # zaten çalışıyor
        self._zed_t = ZedThread()
        self._zed_t.frame.connect(self._on_zed_raw)
        self._zed_t.log.connect(self.sys_log.log)
        self._zed_t.start()
        self.sys_log.log("ZED/webcam görüntüsü yeniden başlatıldı.", T.BLUE)

    def _toggle_engel(self, checked):
        if checked:
            self._start_engel_proc()
        else:
            self._stop_engel_proc()

    def _on_engel_mesafe_changed(self, val):
        """Mesafe spinbox değişince çalışan engel.py prosesi yeniden başlatılır.
        BEV (webcam) görsel modda, eşikten etkilenmez."""
        if self._engel_proc and self._engel_proc.poll() is None:
            self._engel_proc.terminate()
            self._engel_proc = None
            QTimer.singleShot(300, self._do_start_engel)

    def _on_zed_raw(self, data):
        if hasattr(self, 'engel_btn') and self.engel_btn.isChecked():
            return
        self._render_zed(data)

    def _on_zed_engel(self, data):
        self._render_zed(data)

    def _on_zed_dist(self, data):
        """engel.py UDP 12347 → 'min_dist' (metre, string).
        Eşik altıysa ve son engelden yeterince uzaklaşıldıysa: haritaya
        kırmızı şerit-kapatma çizgisi ekle ve engel_log.csv'ye kaydet."""
        # 1) Veriyi parse et
        try:
            min_dist = float(data.decode('utf-8').strip())
        except (ValueError, AttributeError, UnicodeDecodeError):
            return

        # 2) Eşik kontrolü — kullanıcı spinbox'ından oku
        try:
            esik = float(self.engel_spin.value())
        except Exception:
            esik = 4.0
        if min_dist >= esik or min_dist <= 0:
            return

        # 3) Son GPS yoksa engel haritada işlemlenemez (konum bilinmiyor)
        d = getattr(self, "_last_gps", None)
        if not d or d.get('lat', 0) == 0 or d.get('lon', 0) == 0:
            return
        lat = float(d['lat']); lon = float(d['lon']); hdg = float(d.get('hdg', 0.0))

        # 4) Debounce — aynı engeli üst üste işaretleme
        import time as _t
        now = _t.time()
        if self._engel_son_lat is not None:
            # Yaklaşık metre cinsinden mesafe (parkur 100m ölçeğinde haversine
            # gerek yok — düz Öklid yeterli)
            dlat_m = (lat - self._engel_son_lat) * 111000.0
            dlon_m = (lon - self._engel_son_lon) * 111000.0 * math.cos(math.radians(lat))
            mesafe = math.sqrt(dlat_m * dlat_m + dlon_m * dlon_m)
            yeterince_uzakta = mesafe >= self.ENGEL_DEBOUNCE_M
            yeterince_eskidi  = (now - self._engel_son_ts) >= self.ENGEL_DEBOUNCE_S
            if not (yeterince_uzakta or yeterince_eskidi):
                return  # spam — yeni engel sayılmaz

        self._engel_son_lat = lat
        self._engel_son_lon = lon
        self._engel_son_ts  = now

        # 5) Haritaya işle
        import datetime as _dt
        ts_str = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if hasattr(self, 'map_view'):
            self.map_view.add_obstacle(lat, lon, hdg, min_dist, ts=ts_str)

        # 6) CSV'ye kaydet — Kayitli-Veri/engel_log.csv (append, başlık yoksa yaz)
        try:
            base = os.path.dirname(os.path.abspath(__file__))
            kayit_dir = os.path.join(base, "Kayitli-Veri")
            os.makedirs(kayit_dir, exist_ok=True)
            self._engel_log_path = os.path.join(kayit_dir, "engel_log.csv")
            yeni_dosya = not os.path.exists(self._engel_log_path)
            with open(self._engel_log_path, "a", encoding="utf-8") as f:
                if yeni_dosya:
                    f.write("tarih,saat,lat,lon,heading,mesafe\n")
                d_str, t_str = ts_str.split(" ")
                f.write(f"{d_str},{t_str},{lat:.7f},{lon:.7f},{hdg:.1f},{min_dist:.2f}\n")
        except Exception as ex:
            self.sys_log.log(f"engel_log.csv yazılamadı: {ex}", T.RED)

        # 7) Sistem log'una ve toast'a bildir
        msg = f"⚠ Engel: {min_dist:.2f}m @ {lat:.6f},{lon:.6f}"
        self.sys_log.log(msg, T.RED)
        if hasattr(self, '_toast'):
            self._toast.show_msg(msg, 1500)

    def _on_bev_frame(self, data):
        """bev.py'den gelen panorama JPEG'i."""
        self.bev_view.update_frame(data)

    def _on_bev_dist(self, data):
        """bev.py'den gelen 'sol_dist,sag_dist' mesafeleri (placeholder veya gerçek)."""
        try:
            sol_str, sag_str = data.decode('utf-8').split(',')
            sol = float(sol_str); sag = float(sag_str)
            self.bev_view.update_distances(sol, sag)
        except Exception:
            pass

    def _on_map_copied(self, msg):
        """MapView tıklayınca koordinat panoya kopyalandı — toast göster."""
        if hasattr(self, '_toast'):
            self._toast.show_msg(msg, 1800)
        self.sys_log.log(msg, T.GREEN)

    def _toggle_map_lock(self):
        """'Araca Kilitlen' butonu basıldı — kilit modunu aç/kapat."""
        if not hasattr(self, "map_view"):
            return
        kilitli = self.map_view.toggle_lock()
        if kilitli:
            self.lock_btn.setText("🔒 Kilit Aç")
            self.sys_log.log("🔒 Harita araca kilitlendi.", T.GREEN)
        else:
            self.lock_btn.setText("🔓 Araca Kilitlen")
            self.sys_log.log("🔓 Harita normal görünüme döndü.", T.MUTED)
        # Buton checked durumu state ile senkron olsun (tıklama ile zaten oluyor
        # ama setChecked ile güvene alalım — örn. dış kodla state değişirse)
        self.lock_btn.setChecked(kilitli)

    def _render_zed(self, data):
        px = QPixmap()
        if px.loadFromData(data):
            # widget sabit yükseklikte — pixmap ona sığdırılır, widget büyümez
            scaled = px.scaled(self.zed.width(), self.zed.height(),
                               Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.zed.setPixmap(scaled)

    # ── Kapatma ──────────────────────────────────────
    # ── AI / LLM ──────────────────────────────────────
    def _ai_busy(self, busy: bool):
        self.ai_input.setEnabled(not busy)
        self.ai_ask_btn.setEnabled(not busy)
        self.ai_quick_btn.setEnabled(not busy)

    def _ai_ask(self):
        """Kullanıcının yazdığı soruyu LLM'e gönder (uzun cevap modu)."""
        if not GACA_AI_OK:
            self.ai_log.log("❌ gaca_ai modülü yok.", T.RED)
            return
        if self._ai_thread and self._ai_thread.isRunning():
            self.ai_log.log("⏳ Önceki sorgu devam ediyor...", T.AMBER)
            return
        soru = self.ai_input.text().strip()
        if not soru:
            return
        self.ai_input.clear()
        self.ai_log.log(f"► {soru}", T.TEXT)
        self.ai_log.log("⏱ LLM düşünüyor... (10-20sn sürebilir)", T.MUTED)
        self._ai_busy(True)
        self._ai_thread = AIAskThread(soru, kisa=False)
        self._ai_thread.cevap.connect(self._ai_on_reply)
        self._ai_thread.hata.connect(lambda e: self.ai_log.log(f"❌ {e}", T.RED))
        self._ai_thread.finished.connect(lambda: self._ai_busy(False))
        self._ai_thread.start()

    def _ai_quick(self):
        """Anlık kısa durum analizi (tek cümle)."""
        if not GACA_AI_OK:
            self.ai_log.log("❌ gaca_ai modülü yok.", T.RED)
            return
        if self._ai_thread and self._ai_thread.isRunning():
            self.ai_log.log("⏳ Önceki sorgu devam ediyor...", T.AMBER)
            return
        self.ai_log.log("► Kısa Durum Analizi", T.TEAL)
        self.ai_log.log("⏱ LLM düşünüyor...", T.MUTED)
        self._ai_busy(True)
        self._ai_thread = AIAskThread(
            "Aracın şu anki durumunu tek cümlede, kısa ve teknik olarak özetle.",
            kisa=True)
        self._ai_thread.cevap.connect(self._ai_on_reply)
        self._ai_thread.hata.connect(lambda e: self.ai_log.log(f"❌ {e}", T.RED))
        self._ai_thread.finished.connect(lambda: self._ai_busy(False))
        self._ai_thread.start()

    def _ai_on_reply(self, cevap: str):
        # LLM'in tam cevabını ayırıcı çizgilerle, çok satırlı şekilde göster
        ayirac = "─" * 40
        self.ai_log.log(ayirac, T.DIM)
        self.ai_log.log(f"GACA:\n{cevap}", T.PURPLE)
        self.ai_log.log(ayirac, T.DIM)

    # ──────────────────────────────────────────────────
    def closeEvent(self, e):
        self._stop()
        if self._tcp_t:    self._tcp_t.stop()
        if self._mav_t:    self._mav_t.stop()
        if self._zed_t:    self._zed_t.stop()
        if hasattr(self, '_udp_cam_t') and self._udp_cam_t: self._udp_cam_t.stop()
        if hasattr(self, '_udp_dist_t') and self._udp_dist_t: self._udp_dist_t.stop()
        if hasattr(self, '_udp_bev_img_t') and self._udp_bev_img_t: self._udp_bev_img_t.stop()
        if hasattr(self, '_udp_bev_dist_t') and self._udp_bev_dist_t: self._udp_bev_dist_t.stop()
        if self._ai_bg:    self._ai_bg.stop(); self._ai_bg.wait(2000)
        if self._ai_thread and self._ai_thread.isRunning():
            self._ai_thread.wait(2000)
        if self._engel_proc and self._engel_proc.poll() is None:
            self._engel_proc.terminate()
        if self._bev_proc and self._bev_proc.poll() is None:
            self._bev_proc.terminate()
        # Arka planda kalmış olabilecek bev.py süreçlerini de temizle
        os.system("pkill -9 -f bev.py")
        e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    win = App()
    win.show()
    sys.exit(app.exec_())
