// B8:D6:1A:43:7A:0A ucube
#pragma region Kütüphaneler
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <iostream>

// ZED Kamera Kütüphanesi
#include <sl/Camera.hpp>

// Şerit takibi için kullanılacak OpenCV kütüphaneleri
#include <opencv2/opencv.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/highgui.hpp>
#include <opencv2/imgproc.hpp>

// Hesaplama gibi işlemlerde kullanılacak kütüphaneler
#include <iterator>
#include <sstream>
#include <fstream>
#include <chrono>
#include <list>
#include <vector>
#include <iomanip>
#include <stdlib.h>
#include <bitset>
#include <filesystem>
#include <termios.h>

// TCP socket kütüphanesi
#include "tcpsocket.hpp"

using namespace std::chrono;
using namespace cv;
using namespace std;

string gonder, serit_gonder;
bool isConnected = false;

cv::Mat blackFrame;
sl::Camera zed; // ZED Kamera objesi

// map fonksiyonu
int mapper(int x, int in_min, int in_max, int out_min, int out_max)
{
    return ((x - in_min) * (out_max - out_min) / (in_max - in_min) + out_min);
}

inline bool ends_with(std::string const &value, std::string const &ending)
{
    if (ending.size() > value.size())
        return false;
    return std::equal(ending.rbegin(), ending.rend(), value.rbegin());
}

#pragma region Variables
const int sample_size = 100;
int minThresh = 150;
int maxThresh = 255;

const int frameCenter = 520;
int linePos, laneCenter, result, mapped_result, laneCenterAvg;

cv::Mat frame, rgb, Matrix, framePers, frameGray, frameThresh, frameEdge, frameFinal, frameFinalDupe, ROILane;
vector<int> histogramLane;
const int minLine = 150;
stringstream ss;
bool working = true;
const int minCmd = 1201;
const int maxCmd = 1400;

// DÜZELTME 1: Ufuk yerine doğrudan yere (aşağıya) bakması için 550 yapıldı
const int roiHeight = 550; 
#pragma endregion

template <typename T>
class MovingAverage
{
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
private:
    std::deque<T> window_;
    T sum_ = 0;
    size_t size_;
};

void calculateThreshold(cv::Mat inputFrameGRAY)
{
    blackFrame = cv::Mat::zeros(frame.size(), CV_8UC1);
    if (inputFrameGRAY.channels() != 1) return;
    if (frame.empty()) return;

    vector<int> thresh(frame.size().height);
    for (int i = 0; i < frame.size().height; i++)
    {
        int sumCount = 0;
        int sumThresh = 0;
        for (int j = 0; j < frame.size().width; j++)
        {
            if(inputFrameGRAY.at<uchar>(i, j) > 140){
                sumThresh += inputFrameGRAY.at<uchar>(i, j);
                sumCount++;
            }
        }
        if (sumCount > 0) { thresh[i] = (sumThresh / sumCount); }
        else { thresh[i] = 0; }
    }
    for (int i = 0; i < frame.size().height; i++)
    {
        for (int j = 0; j < frame.size().width; j++)
        {
            if (inputFrameGRAY.at<uchar>(i, j) < thresh[i] + 5) { blackFrame.at<uchar>(i, j) = 0; }
            else { blackFrame.at<uchar>(i, j) = 255; }
        }
    }
    minThresh = sum(thresh)[0] / frame.size().width + 10;
}

void threshold()
{
    // DÜZELTME 2: Arka plandaki camları maskele (Işık patlamasını önler)
    cv::Rect topHalf(0, 0, frame.cols, frame.rows / 2 + 50); 
    rectangle(frame, topHalf, Scalar(0, 0, 0), FILLED);

    cvtColor(frame, frameGray, COLOR_RGB2GRAY);
    calculateThreshold(frameGray);
    inRange(blackFrame, 240, 255, frameThresh);

    cv::Mat element = getStructuringElement(MORPH_RECT, Size(5, 5));
    erode(frameThresh, frameThresh, element);
    dilate(frameThresh, frameThresh, element);

    Canny(frameGray, frameEdge, 400, 600, 3, false);
    add(frameThresh, frameEdge, frameFinal);
    cvtColor(frameFinal, frameFinal, COLOR_GRAY2RGB);
    cvtColor(frameFinal, frameFinalDupe, COLOR_RGB2BGR);
}

void histogram()
{
    histogramLane.resize(frame.size().width);
    histogramLane.clear();
    for (int i = 0; i < frame.size().width; i++)
    {
        ROILane = frameFinal(cv::Rect(i, roiHeight, 1, 50));
        divide(255, ROILane, ROILane);
        histogramLane.push_back((int)(sum(ROILane)[0]));
    }
}

void laneFinder()
{
    vector<int>::iterator linePtr;
    linePtr = max_element(histogramLane.begin(), histogramLane.end());
    linePos = distance(histogramLane.begin(), linePtr);
    line(frame, Point2f(linePos, roiHeight), Point2f(linePos, roiHeight + 50), Scalar(0, 255, 255), 6);
}

void laneCenterer()
{
    laneCenter = linePos - 400;
    MovingAverage<double> avg(sample_size);
    laneCenterAvg = laneCenter;

    line(frame, Point2f(laneCenterAvg, roiHeight), Point2f(laneCenterAvg, roiHeight + 50), Scalar(255, 255, 0), 5);
    line(frame, Point2f(frameCenter, roiHeight), Point2f(frameCenter, roiHeight + 50), Scalar(255, 0, 0), 5);

    result = laneCenterAvg - frameCenter;

    // DÜZELTME 3: Hatalı operatör (==) düzeltildi
    if (result > 350) { result = 350; }
    if (result < -350) { result = -350; }

    mapped_result = mapper(result, -350, 350, minCmd, maxCmd);
    if (mapped_result < minCmd) { mapped_result = minCmd; }
    if (mapped_result > maxCmd) { mapped_result = maxCmd; }
}

void laneDetection()
{
    cvtColor(frame, rgb, COLOR_BGR2RGB);
    threshold();
    histogram();
    laneFinder();
    laneCenterer();

    ss.str(" ");
    ss.clear();
    ss << "Result = " << result;
    putText(frame, ss.str(), Point2f(1, 50), 0, 1, Scalar(0, 0, 255), 2);

    ss.str(" ");
    ss.clear();
    ss << "Mapped Result = " << mapped_result;
    putText(frame, ss.str(), Point2f(1, 150), 0, 1, Scalar(0, 0, 255), 2);
}

void setupZED()
{
    sl::InitParameters init_params;
    init_params.camera_resolution = sl::RESOLUTION::HD720;
    init_params.camera_fps = 30;

    sl::ERROR_CODE err = zed.open(init_params);
    if (err != sl::ERROR_CODE::SUCCESS) {
        cout << "ZED Kamera Acilamadi! Hata: " << err << endl;
        exit(1);
    }
    cout << "ZED Kamera Basariyla Acildi!" << endl;
}

int main()
{
    TCPSocket tcpSocket([](int errorCode, std::string errorMessage){
        cout << "Socket error:" << errorCode << " : " << errorMessage << endl;
    });

    tcpSocket.onMessageReceived = [](string message) {
        // cout << "Mesaj alindi: " << message << endl;
    };

    tcpSocket.onSocketClosed = [](int errorCode){
        cout << "Baglanti kapandi: " << errorCode << endl;
        isConnected = false;
    };

    tcpSocket.Connect("192.168.1.126", 12345, [&] {
        cout << "Araca (192.168.1.126) baglanti basarili!" << endl;
        isConnected = true;
        tcpSocket.Send("#serit*");
    },
    [](int errorCode, std::string errorMessage){
        cout << "Baglanti Hatasi: " << errorCode << " - " << errorMessage << endl;
    });

    // ZED'i başlat
    setupZED();
    
    sl::Mat zed_image; // ZED'den gelen ham veri

    while (working)
    {
        // Görüntüyü ZED'den yakala
        if (zed.grab() == sl::ERROR_CODE::SUCCESS) {
            // Sadece sol gözün görüntüsünü al
            zed.retrieveImage(zed_image, sl::VIEW::LEFT);
            
            // ZED görüntüsünü (sl::Mat) OpenCV formatına (cv::Mat) çevir
            cv::Mat cv_rgba(zed_image.getHeight(), zed_image.getWidth(), CV_8UC4, zed_image.getPtr<sl::uchar1>(sl::MEM::CPU));
            cv::cvtColor(cv_rgba, frame, cv::COLOR_BGRA2BGR);

            // Şerit takibi algoritmamızı çalıştır
            laneDetection();

            namedWindow("Frame", WINDOW_KEEPRATIO);
            resizeWindow("Frame", 1280, 720);
            imshow("Frame", frame);

            namedWindow("Thresh", WINDOW_KEEPRATIO);
            resizeWindow("Thresh", 1280, 720);
            imshow("Thresh", frameThresh);

            gonder = "SN" + to_string(mapped_result);
            serit_gonder = "#" + gonder + "\n*";
            // cout << "Gonderilen: " << serit_gonder << endl;

            if (isConnected) {
                tcpSocket.Send(serit_gonder);
            }
        }

        if (waitKey(1) == 27) // ESC'ye basılınca çık
        {
            destroyAllWindows();
            zed.close(); // ZED'i düzgünce kapat
            working = false;
            return 0;
        }
    }
    return 0;
}
