import csv
import time
import os
from pymavlink import mavutil
from qgis.core import (
    QgsApplication, QgsVectorLayer, QgsFields, QgsField, QgsPointXY,
    QgsGeometry, QgsFeature, QgsCoordinateReferenceSystem,
    QgsVectorFileWriter, QgsWkbTypes, QgsCoordinateTransformContext
)
from PyQt5.QtCore import QVariant

def csv_to_gpkg(csv_path, gpkg_path, layer_name="konumlar"):
    print("\n[INFO] GPKG dönüştürme işlemi başlıyor...")
    
    # QGIS'i başlat
    qgs = QgsApplication([], False)
    qgs.initQgis()

    # Alanları tanımla
    fields = QgsFields()
    fields.append(QgsField("latitude", QVariant.Double))
    fields.append(QgsField("longitude", QVariant.Double))
    fields.append(QgsField("heading", QVariant.Double))

    # Koordinat sistemi
    crs = QgsCoordinateReferenceSystem("EPSG:4326")

    # QGIS 3 Güncel Kayıt Ayarları
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    transform_context = QgsCoordinateTransformContext()

    # GeoPackage yazıcıyı oluştur
    writer = QgsVectorFileWriter.create(
        gpkg_path,          # Dosya yolu
        fields,             # Sütunlar
        QgsWkbTypes.Point,  # Geometri
        crs,                # Koordinat sistemi
        transform_context,  # Yeni dönüşüm bağlamı
        options             # Format ayarları
    )

    if writer.hasError() != QgsVectorFileWriter.NoError:
        print(f"[ERROR] GeoPackage yazılamadı: {writer.errorMessage()}")
        return

    # Oluşturduğumuz CSV'yi oku ve noktalara çevir
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                lat = float(row["latitude"])
                lon = float(row["longitude"])
                heading = float(row["heading"])

                point = QgsPointXY(lon, lat)
                feature = QgsFeature()
                feature.setGeometry(QgsGeometry.fromPointXY(point))
                feature.setAttributes([lat, lon, heading])
                writer.addFeature(feature)
            except ValueError:
                continue  # Hatalı/boş satırları atla

    del writer
    qgs.exitQgis()

    print(f"[✅] GPKG dosyası başarıyla oluşturuldu: {gpkg_path}")


def main():
    # Tüm çıktılar Kayitli-Veri/ klasörüne
    _BASE = os.path.dirname(os.path.abspath(__file__))
    _KAYIT = os.path.join(_BASE, "Kayitli-Veri")
    os.makedirs(_KAYIT, exist_ok=True)
    csv_filename = os.path.join(_KAYIT, "canli_log.csv")
    gpkg_filename = os.path.join(_KAYIT, "canli_log.gpkg")
    print(f"[INFO] Kayit klasoru: {_KAYIT}")

    # MAVLink bağlantısını kur
    mav_port = os.environ.get("GPS_PORT", "/dev/ttyACM0")
    connection = mavutil.mavlink_connection(mav_port, baud=57600)
    print(f"[INFO] MAVLink bağlantısı bekleniyor... ({mav_port})")

    # Verileri senkronize etmek için geçici değişkenler
    current_lat = None
    current_lon = None
    current_heading = None

    # CSV dosyasını yazma modunda aç
    with open(csv_filename, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        # Başlıkları yaz
        writer.writerow(["latitude", "longitude", "heading"])

        try:
            print("[INFO] Veri akışı başladı... Kaydı bitirmek ve GPKG oluşturmak için Ctrl+C'ye basın.")
            while True:
                msg = connection.recv_match(type=['GLOBAL_POSITION_INT', 'VFR_HUD'], blocking=True)
                if not msg:
                    continue

                # Konum verisi geldiyse güncelle
                if msg.get_type() == 'GLOBAL_POSITION_INT':
                    current_lat = msg.lat / 1e7
                    current_lon = msg.lon / 1e7
                # Yön verisi geldiyse güncelle
                elif msg.get_type() == 'VFR_HUD':
                    current_heading = msg.heading

                # Elimizde hem konum hem yön verisi varsa (ve yeni bir konum geldiyse) CSV'ye kaydet
                if msg.get_type() == 'GLOBAL_POSITION_INT' and current_lat is not None and current_heading is not None:
                    writer.writerow([current_lat, current_lon, current_heading])
                    f.flush() # Veriyi diske anında yaz
                    print(f"Kaydedildi -> LAT: {current_lat:.7f}, LON: {current_lon:.7f}, HDG: {current_heading:.1f}°")

        except KeyboardInterrupt:
            print("\n[INFO] Veri okuma kullanıcı tarafından durduruldu.")

    # while döngüsü Ctrl+C ile kırıldıktan sonra dosya kapanır.
    # Kapanan dosyayı hemen QGIS fonksiyonuna göndererek GPKG'ye çeviriyoruz.
    csv_to_gpkg(csv_filename, gpkg_filename)


if __name__ == "__main__":
    main()