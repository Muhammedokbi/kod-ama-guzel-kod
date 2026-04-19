#include <iostream>
#include <numeric>
#include <iomanip>
#include <chrono>
#include <stdlib.h>
#include <vector>
#include <algorithm>
#include <string>
#include <sstream>
#include <thread>
#include <deque>

// ZED include
#include <sl/Camera.hpp>
// OpenCV include
#include <opencv2/opencv.hpp>
#include <opencv2/imgproc.hpp>
// TCP KÜTÜPHANESİ
#include "tcpsocket.hpp"
#include "basesocket.hpp" 

using namespace sl;
using namespace cv;
using namespace std::chrono_literals;
using namespace std::chrono;
using namespace std;

// ... (Kamera ve Global Değişken Tanımlamaları aynen kalır)
const int SN_ENGEL_CAM = 14913510; 
const int SN_SERIT_CAM = 10029681; 
sl::Camera zed_engel; 
sl::Camera zed_serit; 
const std::string TARGET_IP = "192.168.1.213";
const int TARGET_PORT = 12345;
bool isConnected = false;
std::chrono::steady_clock::time_point son_gonderme_zamani = steady_clock::now();
const int GONDERME_ARALIGI_MS = 50; 
sl::Mat serit_image, engel_depth_map;
cv::Mat frame, cvDepthMap, frameGray, frameThresh, blackFrame, frameFinal; 
const int frameCenter = 640; 
const int sample_size = 10;          
const float DIREKSIYON_KAZANC = 1.5f; 
const int outMinCmd = 0;             
const int outMaxCmd = 200;           
const int roiHeight = 600; 
const int roiSearchHeight = 100; 
const int totalWidth = 1280;
const int roiXStart = 320; 
const int roiXWidth = totalWidth - (2 * roiXStart); 
vector<int> histogramLane;
int leftLinePos, rightLinePos, laneCenter; 
const int ynoktasi = 50; 
const int roi_y = 500; 
const float ENGEL_ESIGI = 1.5f;     
const float TEHLIKELI_ESIK = 0.50f; 
int ort_depth = 10;
bool engel_tespit_edildi = false;
cv::Scalar yellow = cv::Scalar(0, 255, 255);
cv::Scalar green = cv::Scalar(0, 255, 0);
cv::Scalar red = cv::Scalar(0, 0, 255);

// Hareketli Ortalama ve Mapper fonksiyonları aynen kalır
int mapper(int x, int in_min, int in_max, int out_min, int out_max)
{
    return ((x - in_min) * (out_max - out_min) / (in_max - in_min) + out_min);
}
template <typename T>
class MovingAverage
{ /* ... (MovingAverage içeriği) ... */
private:
    std::deque<T> window_;
    T sum_ = 0;
    size_t size_;
public:
    explicit MovingAverage(size_t size) : size_(size) {}
    T Next(T value)
    {
        window_.push_back(value);
        sum_ += value;
        if (window_.size() > size_)
        {
            sum_ -= window_.front();
            window_.pop_front();
        }
        return sum_ / window_.size();
    }
};
MovingAverage<double> avgCenter(sample_size);
void openDualZED() { /* ... (openDualZED içeriği) ... */
    InitParameters init_params_engel;
    init_params_engel.input.setFromSerialNumber(SN_ENGEL_CAM);
    init_params_engel.camera_resolution = RESOLUTION::HD720;
    init_params_engel.camera_fps = 30;
    init_params_engel.depth_mode = DEPTH_MODE::NEURAL; 

    ERROR_CODE state_engel = zed_engel.open(init_params_engel);
    if (state_engel != ERROR_CODE::SUCCESS) { cout << "Engel Kamerasi Acma Hatasi (" << SN_ENGEL_CAM << "): " << sl::toString(state_engel) << endl; exit(-1); }
    cout << "Engel Kamerasi Basariyla Acildi." << endl;

    InitParameters init_params_serit;
    init_params_serit.input.setFromSerialNumber(SN_SERIT_CAM);
    init_params_serit.camera_resolution = RESOLUTION::HD720;
    init_params_serit.camera_fps = 30;
    init_params_serit.depth_mode = DEPTH_MODE::PERFORMANCE; 

    ERROR_CODE state_serit = zed_serit.open(init_params_serit);
    if (state_serit != ERROR_CODE::SUCCESS) { cout << "Serit Kamerasi Acma Hatasi (" << SN_SERIT_CAM << "): " << sl::toString(state_serit) << endl; if(zed_engel.isOpened()) zed_engel.close(); exit(-1); }
    cout << "Serit Kamerasi Basariyla Acildi." << endl;
}
void calculateThreshold(cv::Mat inputFrameGRAY) { /* ... (calculateThreshold içeriği) ... */
    if (inputFrameGRAY.channels() != 1 || inputFrameGRAY.empty()) return;
    blackFrame = cv::Mat::zeros(inputFrameGRAY.size(), CV_8UC1);
    vector<int> thresh(inputFrameGRAY.size().height);
    
    for (int i = 0; i < inputFrameGRAY.size().height; i++) {
        int sumCount = 0;
        int sumThresh = 0;
        for (int j = 0; j < inputFrameGRAY.size().width; j++) {
            if(inputFrameGRAY.at<uchar>(i, j) > 140){
                sumThresh += inputFrameGRAY.at<uchar>(i, j);
                sumCount++;
            }
        }
        thresh[i] = (sumCount > 0) ? (sumThresh / sumCount) : 0;
    }
    for (int i = 0; i < inputFrameGRAY.size().height; i++) {
        for (int j = 0; j < inputFrameGRAY.size().width; j++) {
            if (inputFrameGRAY.at<uchar>(i, j) < thresh[i] + 5)
                blackFrame.at<uchar>(i, j) = 0;
            else
                blackFrame.at<uchar>(i, j) = 255;
        }
    }
}
int seritTakibi(cv::Mat& displayFrame) { /* ... (seritTakibi içeriği) ... */
    cvtColor(displayFrame, frameGray, COLOR_BGR2GRAY);
    calculateThreshold(frameGray);
    inRange(blackFrame, 240, 255, frameThresh);     
    cv::Mat element = getStructuringElement(MORPH_RECT, Size(5, 5));
    erode(frameThresh, frameThresh, element);
    dilate(frameThresh, frameThresh, element);

    cv::Mat frameEdge;
    Canny(frameGray, frameEdge, 400, 600, 3, false);
    add(frameThresh, frameEdge, frameFinal);

    cv::Rect roiRect(roiXStart, roiHeight, roiXWidth, roiSearchHeight);
    cv::Mat ROILane = frameFinal(roiRect);     
    histogramLane.resize(roiXWidth); 
    histogramLane.clear();

    for (int i = 0; i < ROILane.cols; i++) {
        cv::Mat col = ROILane.col(i);
        histogramLane.push_back((int)(sum(col)[0] / 255)); 
    }
    
    int halfWidth = roiXWidth / 2;
    vector<int>::iterator rightPtr = max_element(histogramLane.begin() + halfWidth, histogramLane.end());
    int roiRightPos = distance(histogramLane.begin(), rightPtr);     
    vector<int>::iterator leftPtr = max_element(histogramLane.begin(), histogramLane.begin() + halfWidth);
    int roiLeftPos = distance(histogramLane.begin(), leftPtr);     

    leftLinePos = roiLeftPos + roiXStart;
    rightLinePos = roiRightPos + roiXStart;
    
    laneCenter = (leftLinePos + rightLinePos) / 2;
    int laneCenterAvg = avgCenter.Next(laneCenter); 

    const int lineLength = 50;
    line(displayFrame, Point2f(leftLinePos, roiHeight), Point2f(leftLinePos, roiHeight + lineLength), Scalar(0, 255, 0), 6);
    line(displayFrame, Point2f(rightLinePos, roiHeight), Point2f(rightLinePos, roiHeight + lineLength), Scalar(0, 255, 0), 6);
    line(displayFrame, Point2f(laneCenterAvg, roiHeight), Point2f(laneCenterAvg, roiHeight + lineLength), Scalar(255, 255, 0), 5);
    line(displayFrame, Point2f(frameCenter, roiHeight), Point2f(frameCenter, roiHeight + lineLength), Scalar(255, 0, 0), 5);
    cv::rectangle(displayFrame, roiRect, cv::Scalar(0, 255, 255), 2); 
    
    int error = laneCenterAvg - frameCenter;
    int amplified_error = (int)(error * DIREKSIYON_KAZANC);

    const int maxOffset = 350; 
    if (amplified_error > maxOffset) { amplified_error = maxOffset; }
    if (amplified_error < -maxOffset) { amplified_error = -maxOffset; }
    
    int mapped_result = mapper(amplified_error, -maxOffset, maxOffset, outMinCmd, outMaxCmd);
    
    if (mapped_result < outMinCmd) { mapped_result = outMinCmd; }
    if (mapped_result > outMaxCmd) { mapped_result = outMaxCmd; }

    stringstream ss;
    ss << "Komut: " << mapped_result << " | Hata: " << error;
    putText(displayFrame, ss.str(), Point2f(10, 50), FONT_HERSHEY_SIMPLEX, 0.7, Scalar(0, 0, 255), 2);

    return mapped_result;
}
void engelTespiti(cv::Mat& displayDepthMap) { /* ... (engelTespiti içeriği) ... */
    engel_tespit_edildi = false;
    const int absolute_y = roi_y + ynoktasi; 

    float averageDistance = 99.0f;
    std::string distanceText = "N/A";

    for (int i = 400; i < displayDepthMap.cols - 400; i += 40) {
        std::vector<float> distances;
        cv::Point point(i, absolute_y); 
        cv::Scalar pointColor;

        for (int j = 0; j < ort_depth; j++) {
            float distance = cvDepthMap.at<float>(absolute_y, i) / 1000.0f; 
            if (std::isfinite(distance)) { distances.push_back(distance); }
        }

        if (!distances.empty()) {
            float totalDistance = std::accumulate(distances.begin(), distances.end(), 0.0);
            averageDistance = totalDistance / distances.size();
            
            if (averageDistance < TEHLIKELI_ESIK) { pointColor = red; engel_tespit_edildi = true; } 
            else if (averageDistance < ENGEL_ESIGI) { pointColor = yellow; } 
            else { pointColor = green; }
            
            std::stringstream stream;
            stream << std::fixed << std::setprecision(2) << averageDistance << "m";
            distanceText = stream.str();
        }
        else { pointColor = cv::Scalar(128, 128, 128); distanceText = "N/A"; averageDistance = 99.0f; }

        cv::circle(displayDepthMap, point, 5, pointColor, -1);
        cv::putText(displayDepthMap, distanceText, cv::Point(i, absolute_y - 20), cv::FONT_HERSHEY_SIMPLEX, 0.4, pointColor, 1);
    }
    
    cv::putText(displayDepthMap, (engel_tespit_edildi ? "!!! ENGEL (SN500) !!!" : "TEMIZ (SN600)"), 
                cv::Point(10, 50), cv::FONT_HERSHEY_SIMPLEX, 0.7, (engel_tespit_edildi ? red : green), 2);
}


// --- Main Fonksiyonu ---

int main(int argc, char *argv[])
{
    cv::namedWindow("Kamera 2 - RGB (Serit Takibi)", cv::WINDOW_AUTOSIZE);
    cv::namedWindow("Kamera 1 - Depth (Engel Tespiti)", cv::WINDOW_AUTOSIZE);

    // --- 1. TCP BAĞLANTISINI AYARLA ---
    TCPSocket tcpSocket([](int errorCode, std::string errorMessage){
        cout << "Socket hatasi:" << errorCode << " : " << errorMessage << endl;
    });

    tcpSocket.onSocketClosed = [](int errorCode){
        cout << "Baglanti kapandi: " << errorCode << endl;
        isConnected = false;
    };

    cout << "Arabaya baglaniliyor: " << TARGET_IP << ":" << TARGET_PORT << " ..." << endl;
    tcpSocket.Connect(TARGET_IP, TARGET_PORT, [&] {
        cout << "Arabaya başarıyla bağlandı." << endl;
        isConnected = true;
        // Başlangıç Komutu: Durma ve Ortala
        tcpSocket.Send("SN500\n"); 
        tcpSocket.Send("SN100\n"); 
    },
    [](int errorCode, std::string errorMessage){
        cout << "Bağlantı hatası: " << errorCode << " : " << errorMessage << endl;
        isConnected = false;
    });

    openDualZED();
    
    // *** YENİ DEĞİŞKEN: Hangi komutun gönderileceğini belirler (0: Hız, 1: Direksiyon) ***
    int gonderme_sirasi = 0; 

    char key = ' ';
    while (key != 'q' && key != 27) 
    {
        ERROR_CODE state_engel = zed_engel.grab();
        ERROR_CODE state_serit = zed_serit.grab();

        if (state_engel == ERROR_CODE::SUCCESS && state_serit == ERROR_CODE::SUCCESS)
        {
            // *** VERİLERİ AL ve İŞLE ***
            zed_engel.retrieveMeasure(engel_depth_map, MEASURE::DEPTH, MEM::CPU); 
            cvDepthMap = cv::Mat(engel_depth_map.getHeight(), engel_depth_map.getWidth(), CV_32FC1, engel_depth_map.getPtr<sl::uchar1>(sl::MEM::CPU));
            sl::Mat depth_map_i;
            zed_engel.retrieveImage(depth_map_i, VIEW::DEPTH, MEM::CPU);
            cv::Mat cvDepthMap_i = cv::Mat(depth_map_i.getHeight(), depth_map_i.getWidth(), CV_8UC4, depth_map_i.getPtr<sl::uchar1>(sl::MEM::CPU));
            
            zed_serit.retrieveImage(serit_image, VIEW::LEFT, MEM::CPU);
            cv::Mat zed_temp_mat(serit_image.getHeight(), serit_image.getWidth(), CV_8UC4, serit_image.getPtr<sl::uchar1>(sl::MEM::CPU));
            cv::cvtColor(zed_temp_mat, frame, cv::COLOR_BGRA2BGR); 

            
            // Karar Verme
            engelTespiti(cvDepthMap_i); 
            int direksiyon_komutu = seritTakibi(frame); 
            
            // --- KOMUT HAZIRLAMA ---
            
            // Direksiyon Komutu (SNxxx\n)
            stringstream yon_ss_ek;
            yon_ss_ek << "SN" << setfill('0') << setw(3) << direksiyon_komutu << "\n";
            string yon_komutu = yon_ss_ek.str();
            
            // Hız Komutu (SNxxx\n)
            string hiz_komutu; 
            if (engel_tespit_edildi) { hiz_komutu = "SN500\n"; } 
            else { hiz_komutu = "SN600\n"; }
            
            // *** TCP KOMUT GÖNDERME MANTIĞI: DÖNÜŞÜMLÜ TEK GÖNDERİM ***
            auto simdi = steady_clock::now();
            auto gecen_sure = duration_cast<milliseconds>(simdi - son_gonderme_zamani).count();
            
            if (isConnected && gecen_sure >= GONDERME_ARALIGI_MS)
            {
                string gonderilen_komut = "";
                
                if (gonderme_sirasi == 0)
                {
                    // Hız komutunu gönder (Engelden dolayı durma öncelikli)
                    tcpSocket.Send(hiz_komutu);
                    gonderilen_komut = hiz_komutu;
                    gonderme_sirasi = 1; // Bir sonraki döngüde direksiyon gönder
                }
                else
                {
                    // Direksiyon komutunu gönder
                    tcpSocket.Send(yon_komutu);
                    gonderilen_komut = yon_komutu;
                    gonderme_sirasi = 0; // Bir sonraki döngüde hız gönder
                }
                
                son_gonderme_zamani = simdi;

                // Konsol Logu
                string current_val = gonderilen_komut.substr(2, 3);
                string komut_tipi = (gonderme_sirasi == 1) ? "HIZ" : "YON";
                cout << "Gonderilen: " << komut_tipi << " (" << current_val << ") " << (engel_tespit_edildi ? " (ENGEL VAR)" : " (TEMİZ)") << " @ " << gecen_sure << "ms\r"; 
                fflush(stdout);
            }
            
            // *** GÖRÜNTÜLERİ GÖSTER ***
            cv::imshow("Kamera 2 - RGB (Serit Takibi)", frame);
            cv::imshow("Kamera 1 - Depth (Engel Tespiti)", cvDepthMap_i);

            key = cv::waitKey(1);
        }
        else
        {
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
    }

    // --- 4. PROGRAMI KAPAT ---
    if(isConnected)
    {
        cout << "\nProgram kapatılıyor... GÜVENLİK KOMUTLARI gönderiliyor." << endl;
        // Güvenli durdurma ve ortalama komutları
        tcpSocket.Send("SN500\n"); 
        tcpSocket.Send("SN100\n");
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
        tcpSocket.Close();
    }
    zed_engel.close();
    zed_serit.close();
    cv::destroyAllWindows();

    return 0;
}
