#include <memory>
#include <string>
#include <cmath>
#include <iostream>
#include <cstdlib>
#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/point_cloud2.hpp"
#include "sensor_msgs/point_cloud2_iterator.hpp"
#include "visualization_msgs/msg/marker_array.hpp"

class ObstacleMonitor : public rclcpp::Node {
public:
    ObstacleMonitor() : Node("obstacle_monitor") {
        // Lidar verisini dinle
        sub_ = this->create_subscription<sensor_msgs::msg::PointCloud2>(
            "/rslidar_points", 10, std::bind(&ObstacleMonitor::topic_callback, this, std::placeholders::_1));
        
        // RViz'e görsel veri göndermek için Publisher oluştur
        pub_ = this->create_publisher<visualization_msgs::msg::MarkerArray>("/obstacle_visual", 10);
    }

private:
    void topic_callback(const sensor_msgs::msg::PointCloud2::SharedPtr msg) const {
        bool obstacle_detected = false;
        int points_in_zone = 0; // Kutuya giren noktaları saymak için sayaç
        
        // GÜRÜLTÜ FİLTRESİ: Kutunun içinde en az kaç nokta olursa engel sayılsın?
        // Gerçek bir cisimde (insan/duvar) yüzlerce nokta olur, 3-5 nokta tozdur.
        const int NOISE_THRESHOLD = 20; 
        
        sensor_msgs::PointCloud2ConstIterator<float> iter_x(*msg, "x");
        sensor_msgs::PointCloud2ConstIterator<float> iter_y(*msg, "y");
        sensor_msgs::PointCloud2ConstIterator<float> iter_z(*msg, "z");

        for (; iter_x != iter_x.end(); ++iter_x, ++iter_y, ++iter_z) {
            float x = *iter_x;
            float y = *iter_y;
            float z = *iter_z;

            // FİLTRE: Menzil 2 Metre
            if (x > 0.1 && x < 2.0 && std::abs(y) < 0.5 && z > -0.2 && z < 1.0) {
                points_in_zone++; // Noktayı say
                
                // Eğer nokta sayısı eşiği geçerse bu gerçek bir engeldir!
                if (points_in_zone >= NOISE_THRESHOLD) {
                    obstacle_detected = true;
                    break; // Eşiği geçtiği an döngüyü kırıp sistemi yormaya gerek yok
                }
            }
        }

        // ==========================================
        // GÖRSELLEŞTİRME (RViz Marker) KISMI
        // ==========================================
        visualization_msgs::msg::MarkerArray marker_array;
        
        // 1. Sanal Kutu (Tarama Alanı)
        visualization_msgs::msg::Marker box_marker;
        box_marker.header.frame_id = msg->header.frame_id; 
        box_marker.header.stamp = this->now();
        box_marker.ns = "zone";
        box_marker.id = 0;
        box_marker.type = visualization_msgs::msg::Marker::CUBE;
        box_marker.action = visualization_msgs::msg::Marker::ADD;
        
        box_marker.pose.position.x = 1.05; 
        box_marker.pose.position.y = 0.0;
        box_marker.pose.position.z = 0.4;
        box_marker.pose.orientation.w = 1.0;
        
        box_marker.scale.x = 1.9;
        box_marker.scale.y = 1.0;
        box_marker.scale.z = 1.2;
        box_marker.color.a = 0.3; 
        
        // 2. Durum Yazısı (Havada Duran Metin)
        visualization_msgs::msg::Marker text_marker;
        text_marker.header.frame_id = msg->header.frame_id;
        text_marker.header.stamp = this->now();
        text_marker.ns = "status_text";
        text_marker.id = 1;
        text_marker.type = visualization_msgs::msg::Marker::TEXT_VIEW_FACING;
        text_marker.action = visualization_msgs::msg::Marker::ADD;
        
        text_marker.pose.position.x = 1.05;
        text_marker.pose.position.y = 0.0;
        text_marker.pose.position.z = 1.2; 
        text_marker.pose.orientation.w = 1.0;
        
        text_marker.scale.z = 0.4; 
        text_marker.color.a = 1.0;

        if (obstacle_detected) {
            box_marker.color.r = 1.0; box_marker.color.g = 0.0; box_marker.color.b = 0.0; 
            text_marker.text = "500: ENGEL VAR!";
            text_marker.color.r = 1.0; text_marker.color.g = 0.0; text_marker.color.b = 0.0; 
            std::cout << "\r\033[1;31m[500] ENGEL TESPIT EDILDI!\033[0m                                " << std::flush;
        } else {
            box_marker.color.r = 0.0; box_marker.color.g = 1.0; box_marker.color.b = 0.0; 
            text_marker.text = "600: YOL ACIK";
            text_marker.color.r = 0.0; text_marker.color.g = 1.0; text_marker.color.b = 0.0; 
            std::cout << "\r\033[1;32m[600] YOL TEMIZ           \033[0m                                " << std::flush;
        }

        marker_array.markers.push_back(box_marker);
        marker_array.markers.push_back(text_marker);
        pub_->publish(marker_array);
    }

    rclcpp::Subscription<sensor_msgs::msg::PointCloud2>::SharedPtr sub_;
    rclcpp::Publisher<visualization_msgs::msg::MarkerArray>::SharedPtr pub_;
};

int main(int argc, char * argv[]) {
    rclcpp::init(argc, argv);
    rclcpp::spin(std::make_shared<ObstacleMonitor>());
    rclcpp::shutdown();
    return 0;
}
