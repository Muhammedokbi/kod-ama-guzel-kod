#include <QApplication>
#include <QWidget>
#include <QKeyEvent>
class TeslaEkrani : public QWidget {
public:
    TeslaEkrani() {
        // İstediğin o ruhsuz gri renk
       setStyleSheet("background-color: #1a1a1a;");
        
        // Pencere kenarlıklarını, kapatma/küçültme butonlarını yok et
        setWindowFlags(Qt::FramelessWindowHint); 
    }
protected:
    // Klavyeyi dinlediğimiz yer burası bebeğim
    void keyPressEvent(QKeyEvent *event) override {
        if (event->key() == Qt::Key_Q) {
            // Q'ya basılınca direkt fişi çekiyoruz
            QApplication::quit(); 
        }
    }
};
int main(int argc, char *argv[]) {
    QApplication app(argc, argv);
    TeslaEkrani window;
    window.showFullScreen(); // Ekranın tamamına yayıl
    return app.exec();
} 
