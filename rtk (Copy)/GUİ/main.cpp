#include <QApplication>
#include <QWidget>
#include <QPushButton>
#include <QVBoxLayout>
#include <QHBoxLayout>
#include <QGraphicsView>
#include <QGraphicsScene>
#include <QGraphicsEllipseItem>
#include <QGraphicsLineItem>
#include <QWheelEvent>
#include <QMouseEvent>
#include <QKeyEvent>
#include <QTcpSocket>
#include <QUdpSocket>
#include <QTimer>
#include <QFile>
#include <QTextStream>
#include <QDebug>
#include <cmath>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

struct Waypoint {
    double lat;
    double lon;
};

// --- Özelleştirilmiş Harita Görünümü Sınıfı ---
class HaritaGorunumu : public QGraphicsView {
    Q_OBJECT
public:
    HaritaGorunumu(QGraphicsScene *scene, QWidget *parent = nullptr) : QGraphicsView(scene, parent) {
        setRenderHint(QPainter::Antialiasing);
        setTransformationAnchor(QGraphicsView::AnchorUnderMouse);
        setViewportUpdateMode(QGraphicsView::FullViewportUpdate);
        setBackgroundBrush(QColor(30, 30, 30));
        setDragMode(QGraphicsView::NoDrag); // Varsayılan olarak kaydırma kapalı, çizim açık
    }

signals:
    void haritayaTiklandi(QPointF sahneKonumu);

protected:
    void wheelEvent(QWheelEvent *event) override {
        double scaleFactor = 1.15;
        if (event->angleDelta().y() > 0) scale(scaleFactor, scaleFactor);
        else scale(1.0 / scaleFactor, 1.0 / scaleFactor);
    }

    // Tıklama ve Ctrl ile Kaydırma Kontrolü
    void mousePressEvent(QMouseEvent *event) override {
        if (event->modifiers() & Qt::ControlModifier) {
            // Eğer Ctrl tuşuna basılıysa haritayı kaydır
            setDragMode(QGraphicsView::ScrollHandDrag);
            QGraphicsView::mousePressEvent(event);
        } else {
            // Ctrl'ye basılmıyorsa rota çizimi için sinyal gönder
            setDragMode(QGraphicsView::NoDrag);
            if (event->button() == Qt::LeftButton) {
                QPointF scenePos = mapToScene(event->pos());
                emit haritayaTiklandi(scenePos);
            }
        }
    }

    void mouseReleaseEvent(QMouseEvent *event) override {
        QGraphicsView::mouseReleaseEvent(event);
        setDragMode(QGraphicsView::NoDrag); // Tıklama bitince kaydırma modunu kapat
    }
};

// --- Ana Kontrol Merkezi Sınıfı ---
class RobotaksiMerkezi : public QWidget {
    Q_OBJECT

public:
    RobotaksiMerkezi(QWidget *parent = nullptr) : QWidget(parent) {
        setWindowTitle("TheGaca Robotaksi - Özel Rota Çizici");
        resize(1024, 768);

        sahne = new QGraphicsScene(this);
        harita = new HaritaGorunumu(sahne);
        
        tcpSocket = new QTcpSocket(this);
        mavlinkSocket = new QUdpSocket(this);
        driveTimer = new QTimer(this);
        
        QVBoxLayout *mainLayout = new QVBoxLayout(this);
        mainLayout->addWidget(harita);

        QHBoxLayout *buttonLayout = new QHBoxLayout();
        QPushButton *btnReset = new QPushButton("Çizilen Rotayı Sıfırla");
        QPushButton *btnConfirm = new QPushButton("Rotayı Onayla ve Arabayı Yürüt");
        
        buttonLayout->addWidget(btnReset);
        buttonLayout->addWidget(btnConfirm);
        mainLayout->addLayout(buttonLayout);

        // Sinyal bağlantıları
        connect(harita, &HaritaGorunumu::haritayaTiklandi, this, &RobotaksiMerkezi::noktaEkle);
        connect(btnReset, &QPushButton::clicked, this, &RobotaksiMerkezi::clearRoute);
        connect(btnConfirm, &QPushButton::clicked, this, &RobotaksiMerkezi::startDriving);

        // Program açılır açılmaz CSV'yi yükle
        QTimer::singleShot(100, this, &RobotaksiMerkezi::loadTrackFromCSV);
    }

public slots:
    void noktaEkle(QPointF pos) {
        if (isDriving) {
            qDebug() << "[UYARI] Araba hareket halindeyken rotayla oynama!";
            return;
        }

        // Tıklanan pikselleri gerçek GPS koordinatlarına çevir
        double lat = ilk_lat - (pos.y() / olcek_carpani);
        double lon = ilk_lon + (pos.x() / olcek_carpani);
        cizilen_rota.append({lat, lon});

        // Ekrana sarı/yeşil nokta çiz
        QGraphicsEllipseItem *n = sahne->addEllipse(pos.x() - 3, pos.y() - 3, 6, 6, QPen(Qt::yellow), QBrush(Qt::yellow));
        kullaniciCizimleri.append(n); // Sıfırlarken sadece bunları sileceğiz

        // Önceki noktayla arasına çizgi çek
        if (cizilen_rota.size() > 1) {
            QPointF prevPos((cizilen_rota[cizilen_rota.size()-2].lon - ilk_lon) * olcek_carpani,
                           -(cizilen_rota[cizilen_rota.size()-2].lat - ilk_lat) * olcek_carpani);
            QGraphicsLineItem *l = sahne->addLine(prevPos.x(), prevPos.y(), pos.x(), pos.y(), QPen(Qt::green, 2));
            kullaniciCizimleri.append(l);
        }

        qDebug() << "Rota Noktası Eklendi -> Lat:" << QString::number(lat, 'f', 7) << "Lon:" << QString::number(lon, 'f', 7);
    }

private:
    void loadTrackFromCSV() {
        QString fileName = "konumlar.csv";
        QFile file(fileName);
        
        if (!file.open(QIODevice::ReadOnly | QIODevice::Text)) {
            qDebug() << "[HATA] Usta," << fileName << "bulunamadı! Program açılamıyor.";
            return;
        }

        QTextStream in(&file);
        bool isFirstLine = true;

        while (!in.atEnd()) {
            QString line = in.readLine();
            if (isFirstLine) { isFirstLine = false; continue; }

            QStringList data = line.split(",");
            if (data.size() >= 2) {
                double lat = data[0].toDouble();
                double lon = data[1].toDouble();

                if (ilk_lat == 0 && ilk_lon == 0) {
                    ilk_lat = lat;
                    ilk_lon = lon;
                }

                double x = (lon - ilk_lon) * olcek_carpani;
                double y = -(lat - ilk_lat) * olcek_carpani; 

                // Pistin sınırlarını mor renkte (QGIS'teki gibi) çiz
                sahne->addEllipse(x - 2, y - 2, 4, 4, QPen(Qt::magenta), QBrush(Qt::magenta));
            }
        }
        file.close();
        harita->fitInView(sahne->itemsBoundingRect(), Qt::KeepAspectRatio);
        qDebug() << "[BİLGİ] Gebze Robotaksi pisti yüklendi! Çizmeye başla. Kaydırmak için CTRL'ye basılı tut.";
    }

    void clearRoute() {
        // Sadece kullanıcının çizdiği rotayı (sarı noktalar ve yeşil çizgiler) sil
        for (auto item : kullaniciCizimleri) {
            sahne->removeItem(item);
            delete item;
        }
        kullaniciCizimleri.clear();
        cizilen_rota.clear();
        
        isDriving = false;
        driveTimer->stop();
        qDebug() << "[BİLGİ] Senin çizdiğin rota sıfırlandı, pist hala duruyor.";
    }

    void startDriving() {
        if (cizilen_rota.isEmpty()) {
            qDebug() << "[UYARI] Lan oğlum, rota çizmeden arabayı nereye yollayacaksın?";
            return;
        }
        qDebug() << "[BİLGİ] Hedef Rota kilitlendi! TCP başlatılıyor...";
        isDriving = true;
        
        // Burada TCP soket bağlayıp MAVLink'ten araç GPS'i okuma kodlarını aktifleştireceksin.
    }

    QGraphicsScene *sahne;
    HaritaGorunumu *harita;
    
    QVector<Waypoint> cizilen_rota;       // Arabanın takip edeceği asıl rota
    QList<QGraphicsItem*> kullaniciCizimleri; // Sahnedeki çizim objelerini tutar (Silmek için)
    
    double ilk_lat = 0;
    double ilk_lon = 0;
    double olcek_carpani = 1000000.0;
    bool isDriving = false;

    QTcpSocket *tcpSocket;
    QUdpSocket *mavlinkSocket;
    QTimer *driveTimer;
};

int main(int argc, char *argv[]) {
    QApplication app(argc, argv);
    RobotaksiMerkezi pencere;
    pencere.show();
    return app.exec();
}

// BU SATIRI SAKIN SİLME YOKSA YİNE MOC HATASI ALIRSIN!
#include "main.moc"
