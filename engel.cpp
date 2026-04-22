#include <iostream>
#include <numeric>
#include <iomanip>
#include <chrono>
#include <stdlib.h>
#include <vector>
#include <algorithm>
// Standard includes
#include <stdio.h>
#include <string.h>
#include <string>

//tcp
#include "tcpsocket.hpp"
#include <queue>
#include <mutex>
#include <thread>

// ZED include
#include <sl/Camera.hpp>

// OpenCV include (for display)
#include <opencv2/opencv.hpp>

#include <functional>
#include <memory>

using namespace sl;
using namespace cv;
using namespace std::chrono_literals;
using namespace std::chrono;
using namespace std;

InitParameters init_parameters;
int64_t start, stop;
int interval = 1000;
// Create a ZED Camera object
sl::Mat image;
cv::Mat cvImage;

sl::Mat depth_map_i;
cv::Mat cvDepthMap_i;

cv::Mat cvDepthMap;

sl::Mat depth_map;
cv::Mat obstacleMap;
std::string pointNumber;
cv::Scalar pointColor;

int ort_depth = 10; // Her noktada kaç ölçüm yapılacağını belirtir
int pointCounter = 0;

const int ynoktasi = 50;

std::string distanceText;
float averageDistance;
float totalDistance;

const int roi_weight = 1280;
const int roi_height = 150;
const int roi_x = 0;
const int roi_y = 500;
char key = ' ';
int kirmizisayac;
bool isConnected = false;
string engel_gonder;

std::string mesaj;
int engelbilgisi_int;

string engelbilgisi; 
string yakinlik;

sl::Camera zed;
sl::ERROR_CODE returned_state;

bool isOpen = false;

cv::Scalar yellow = cv::Scalar(0, 255, 255);
cv::Scalar green = cv::Scalar(0, 255, 0);
cv::Scalar red = cv::Scalar(0, 0, 255);

std::vector<Scalar> colors = {red};

cv::Scalar target = red;
cv::Scalar target2 = yellow;
int serialengel = 14913510;
int serial2 = 10029681;

void opencamera()
{

  init_parameters.camera_resolution = RESOLUTION::HD720; // 1920x1080 1280x720
  init_parameters.depth_mode = DEPTH_MODE::NEURAL;
  init_parameters.camera_fps = 30;
  init_parameters.input.setFromSerialNumber(serialengel); // Set the serial number here

  // Open the camera
  auto returned_state = zed.open(init_parameters);
  // Capture new images until 'q' is pressed
  if (returned_state != ERROR_CODE::SUCCESS)
  {
    std::cout << "Camera Open: " << sl::toString(returned_state) << ". Exit program." << std::endl;
  }
}

void camsettings()
{
  // Retrieve left image
  zed.retrieveImage(image, VIEW::LEFT);
  zed.retrieveImage(depth_map_i, VIEW::DEPTH);
  zed.retrieveMeasure(depth_map, MEASURE::DEPTH);

  cvImage = cv::Mat(image.getHeight(), image.getWidth(), CV_8UC4, image.getPtr<sl::uchar1>(sl::MEM::CPU));
  cvDepthMap_i = cv::Mat(depth_map_i.getHeight(), depth_map_i.getWidth(), CV_8UC4, depth_map_i.getPtr<sl::uchar1>(sl::MEM::CPU));
  cvDepthMap = cv::Mat(depth_map.getHeight(), depth_map.getWidth(), CV_32FC1, depth_map.getPtr<sl::uchar1>(sl::MEM::CPU));

  cv::Rect roi(roi_x, roi_y, roi_weight, roi_height); // x,y,w,h
  obstacleMap = cvDepthMap_i(roi);
}
void goruntuler()
{
  cv::imshow("Image", cvImage);
  cv::imshow("Depth Map i", cvDepthMap_i);
  // cv::imshow("Depth Map", cvDepthMap);
  // cv::imshow("Obstacle Map", obstacleMap);
}
void points()
{
  pointCounter = 0;
  colors.clear();

  for (int i = 400; i < obstacleMap.cols - 400 ; i += 40)
  {
    std::vector<float> distances;
    cv::Point point(i, ynoktasi); // x,y
    distances.clear();

    for (int j = 0; j < ort_depth; j++)
    {
      float distance = cvDepthMap.at<float>(500, i) / 1000.0f; // y,x // mesafe bilgisini al metreye çevir
      distances.push_back(distance);
    }

    // Ortalama mesafeyi hesapla
    totalDistance = std::accumulate(distances.begin(), distances.end(), 0.0);
    averageDistance = totalDistance / distances.size();
    std::stringstream stream;
    stream << std::fixed << std::setprecision(2) << averageDistance; // 2 ondalık basamağa azalt
    distanceText = stream.str();

    //pointColor = (averageDistance < 1.0) ? cv::Scalar(0, 0, 255) : cv::Scalar(0, 255, 0);
    pointColor = (4.0 > averageDistance) ? ((2.5 < averageDistance) ? cv::Scalar(0, 255, 255) : cv::Scalar(0, 0, 255)) : cv::Scalar(0, 255, 0);// furkimaaaaaa
    cv::circle(obstacleMap, point, 5, pointColor, -1); // image, center, radius, color, thickness

    colors.push_back(pointColor);
  
    // Nokta numarasını yazdır
    pointNumber = std::to_string(pointCounter); 

    cv::putText(obstacleMap, pointNumber, cv::Point(i, ynoktasi + 20), cv::FONT_HERSHEY_SIMPLEX, 0.4, cv::Scalar(0, 0, 255), 1);
    cv::putText(obstacleMap, distanceText, cv::Point(i, ynoktasi - 20), cv::FONT_HERSHEY_SIMPLEX, 0.4, cv::Scalar(0, 255, 0), 1);
    pointCounter++; // Nokta sayacını artırynoktasi
 /*   for (size_t idx = 0; idx < colors.size(); ++idx)
    {
        if (colors[idx] == cv::Scalar(0, 0, 255))
        { 
          kirmizisayac = idx;
//          std::cout << "Point " << kirmizisayac << " is red." << std::endl;
        }
        else if(colors[idx] == cv::Scalar(0, 255, 0))
        {
          kirmizisayac = 50;
    //      std::cout << "Point " << idx << " is red." << std::endl;

        }
      // engelbilgisi_int = kirmizisayac;
    }*/

    goruntuler();
  }

  // Print which points are red
}

void gonder()
{
  int cnt = count(colors.begin(), colors.end(), target);
  if (cnt > 0) // bgr
  {
    engelbilgisi = "Engel var";

  }
  else
  {
    int cnt2 = count(colors.begin(), colors.end(), target2);
    if (cnt2 > 0)
    {
      engelbilgisi = "4 metre";
    }
    else
    {
      engelbilgisi = "Engel yok";
    }
  }

}

void client()
{   
	// Initialize socket.
    TCPSocket tcpSocket([](int errorCode, std::string errorMessage){
        cout << "Socket creation error:" << errorCode << " : " << errorMessage << endl;
    });

    // Start receiving from the host.
    tcpSocket.onMessageReceived = [](string message) {
        cout << "Message from the Server: " << message << endl;
    };
    
    // On socket closed:
    tcpSocket.onSocketClosed = [](int errorCode){
        cout << "Connection closed: " << errorCode << endl;
        isConnected = false;
    };

    // Connect to the host.
    tcpSocket.Connect("localhost", 8888, [&] {
        cout << "Connected to the server successfully." << endl;
        isConnected = true;

        // Send String:
        tcpSocket.Send("#engel*");
    },
    [](int errorCode, std::string errorMessage){
        // CONNECTION FAILED
        cout << errorCode << " : " << errorMessage << endl;
    });

    // You should do an input loop so the program will not end immediately:
    // Because socket listenings are non-blocking.
    //getline(cin, input);
    engel_gonder = "#" + engelbilgisi + "*";
    while (engel_gonder != "exit")
    {
     // Minimum 500ms delay between each message
     	returned_state = zed.grab();

    	if (returned_state == ERROR_CODE::SUCCESS && isConnected)
    	{
      		camsettings();
      		points();
      		gonder();
      		engel_gonder = "#" + engelbilgisi + "*";
      		cout  << engel_gonder + " \n";
      		tcpSocket.Send(engel_gonder);
		
      		waitKey(1);
      	/*if (key == 27 or key == 113)
      	{
        	destroyAllWindows();
        	working = false; rosdan kalma
        	exit(1);
      	}*/
   	}
    	//std::this_thread::sleep_for(std::chrono::milliseconds(200)); 
        tcpSocket.Send(engel_gonder);
        engel_gonder = engelbilgisi;
    }

    tcpSocket.Close();

}

int main(int argc, char *argv[])
{
  while(1){
    opencamera();
    returned_state = zed.grab();

    client();
    }
  zed.close();
 
  return 0;
}