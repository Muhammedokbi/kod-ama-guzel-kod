#include <sl/Camera.hpp>
#include <opencv2/opencv.hpp>
#include <iostream>
#include <vector>
#include "tcpsocket.hpp"

using namespace std;
using namespace cv;

// --- AYARLAR ---
const int FRAME_WIDTH = 1280;
const int FRAME_HEIGHT = 720;
const int STEER_MIN = 1201;
const int STEER_MAX = 1400;
const int STEER_CENTER = 1300;

sl::Camera zed;
bool isConnected = false;

// ROI: Kameranın sadece yola bakan alt kısmı
Rect roiRect(0, 400, 1280, 320); 

// Direksiyon yumuşatma (Low-pass filter) için önceki değer
float smoothed_steer = STEER_CENTER;

int getAdvancedLaneCenter(Mat& frame, Mat& debugThresh) {
    Mat roi = frame(roiRect);
    Mat hls, white_mask;
    
    // 1. HLS Renk Uzayına Geçiş (Işık değişimlerine çok daha dayanıklıdır)
    cvtColor(roi, hls, COLOR_BGR2HLS);
    
    // 2. Beyaz Rengi Maskeleme (H: 0-180, L: 180-255 (Parlaklık), S: 0-255)
    // Eğer ortam daha karanlıksa 180'i 150'ye düşürebilirsin.
    inRange(hls, Scalar(0, 180, 0), Scalar(180, 255, 255), white_mask);

    // 3. Morfolojik Filtreler (Gürültü silici - Ufak tefek beyaz noktaları yok eder)
    Mat kernel = getStructuringElement(MORPH_RECT, Size(5, 5));
    morphologyEx(white_mask, white_mask, MORPH_OPEN, kernel);
    morphologyEx(white_mask, white_mask, MORPH_CLOSE, kernel);
    
    debugThresh = white_mask.clone(); // Ekranda görmek için dışarı aktar

    // 4. Sütun bazlı Histogram
    Mat histogram;
    reduce(white_mask, histogram, 0, REDUCE_SUM, CV_32S);

    // 5. Çift Şerit Algılama (Görüntüyü ikiye böl)
    int midpoint = histogram.cols / 2;
    Point leftLoc, rightLoc;
    
    // Sol yarıda en yoğun beyazı bul
    minMaxLoc(histogram.colRange(0, midpoint), NULL, NULL, NULL, &leftLoc);
    // Sağ yarıda en yoğun beyazı bul
    minMaxLoc(histogram.colRange(midpoint, histogram.cols), NULL, NULL, NULL, &rightLoc);

    int leftX = leftLoc.x;
    int rightX = rightLoc.x + midpoint; // Sağ tarafın x koordinatını offset ile düzelt

    // 6. Eksik Şerit Kontrolü ve Merkez Hesaplama
    int laneCenter = FRAME_WIDTH / 2; // Varsayılan merkez
    
    // Sadece maskede yeterince beyaz piksel varsa o şeridi "geçerli" say
    bool leftValid = histogram.at<int>(0, leftLoc.x) > 1000; 
    bool rightValid = histogram.at<int>(0, rightLoc.x) > 1000;

    if (leftValid && rightValid) {
        // İki şerit de varsa tam ortasını al
        laneCenter = (leftX + rightX) / 2;
        line(frame, Point(leftX, 400), Point(leftX, 720), Scalar(0, 255, 255), 4); // Sol Sarı
        line(frame, Point(rightX, 400), Point(rightX, 720), Scalar(255, 0, 0), 4); // Sağ Mavi
    } 
    else if (leftValid) {
        // Sadece sol şerit varsa (Kamera sağa kaymıştır), tahmini bir sağ şerit uydur
        laneCenter = leftX + 350; // 350 piksel tahmini şerit yarı genişliği
        line(frame, Point(leftX, 400), Point(leftX, 720), Scalar(0, 255, 255), 4);
    } 
    else if (rightValid) {
        // Sadece sağ şerit varsa
        laneCenter = rightX - 350; 
        line(frame, Point(rightX, 400), Point(rightX, 720), Scalar(255, 0, 0), 4);
    }

    return laneCenter;
}

int main() {
    // --- TCP SETUP ---
    TCPSocket tcpSocket([](int err, string msg) { cout << "Hata: " << msg << endl; });
    tcpSocket.Connect("192.168.1.126", 12345, [&] {
        cout << "Araca Baglanti Basarili!" << endl;
        isConnected = true;
    }, [](int err, string msg){ cout << "TCP Hatasi: " << msg << endl; });

    // --- ZED SETUP ---
    sl::InitParameters init_params;
    init_params.camera_resolution = sl::RESOLUTION::HD720;
    init_params.camera_fps = 30;

    if (zed.open(init_params) != sl::ERROR_CODE::SUCCESS) {
        cout << "ZED Acilamadi!" << endl;
        return -1;
    }

    sl::Mat zed_image;
    Mat cv_frame, thresh_debug;

    while (true) {
        if (zed.grab() == sl::ERROR_CODE::SUCCESS) {
            zed.retrieveImage(zed_image, sl::VIEW::LEFT);
            cv_frame = Mat(zed_image.getHeight(), zed_image.getWidth(), CV_8UC4, zed_image.getPtr<sl::uchar1>(sl::MEM::CPU));
            cvtColor(cv_frame, cv_frame, COLOR_BGRA2BGR);

            // Şerit merkezini hesapla
            int laneCenter = getAdvancedLaneCenter(cv_frame, thresh_debug);
            
            // Hata hesaplama
            int error = laneCenter - (FRAME_WIDTH / 2);
            
            // Direksiyon açısı (Proportional Control - Kp: 0.2)
            float target_steer = STEER_CENTER + (error * 0.2); 
            
            // Sınırları Koru
            if (target_steer < STEER_MIN) target_steer = STEER_MIN;
            if (target_steer > STEER_MAX) target_steer = STEER_MAX;

            // Low-Pass Filter (Yumuşatma) - Araç zangır zangır titremesin diye
            // 0.3 katsayısı yeni değeri, 0.7 önceki değeri temsil eder. (İstediğin gibi oyna)
            smoothed_steer = (0.3 * target_steer) + (0.7 * smoothed_steer);

            int final_steer = (int)smoothed_steer;

            // Veriyi gönder
            string data = "#SN" + to_string(final_steer) + "*\n";
            if (isConnected) {
                tcpSocket.Send(data);
            }

            // GÖRSELLEŞTİRME (Debugging)
            // Çıkan sonucu ekrana yaz
            putText(cv_frame, "Hata (Error): " + to_string(error), Point(30, 50), FONT_HERSHEY_SIMPLEX, 1, Scalar(0, 0, 255), 2);
            putText(cv_frame, "Direksiyon: " + to_string(final_steer), Point(30, 100), FONT_HERSHEY_SIMPLEX, 1, Scalar(0, 255, 0), 2);
            
            // Hedef Merkez Çizgisi (Yeşil)
            line(cv_frame, Point(laneCenter, 400), Point(laneCenter, 720), Scalar(0, 255, 0), 5);
            // Ekran Merkezi (Kırmızı referans noktası)
            circle(cv_frame, Point(FRAME_WIDTH / 2, 600), 8, Scalar(0, 0, 255), -1);

            imshow("Ultra ZED Tracker", cv_frame);
            
            // Orijinal görüntünün siyah-beyaz halini ikinci bir pencerede aç (Senin sağ alttaki pencerenin düzelmiş hali)
            imshow("HLS White Mask", thresh_debug);
        }

        if (waitKey(1) == 27) break; // ESC ile çıkış
    }

    zed.close();
    return 0;
}
