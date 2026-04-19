#include <memory>
#include <cmath>
#include <vector>
#include <iostream>
#include <cstdio>
#include <Eigen/Dense>
#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/point_cloud2.hpp"
#include "sensor_msgs/point_cloud2_iterator.hpp"
#include "visualization_msgs/msg/marker_array.hpp"

class LaneMonitor : public rclcpp::Node {
public:
    LaneMonitor() : Node("lane_monitor") {
        sub_ = this->create_subscription<sensor_msgs::msg::PointCloud2>(
            "/rslidar_points", 10, std::bind(&LaneMonitor::topic_callback, this, std::placeholders::_1));
        
        pub_ = this->create_publisher<visualization_msgs::msg::MarkerArray>("/lane_visual", 10);
    }

private:
    Eigen::VectorXd polyfit(const std::vector<double>& x_vals, const std::vector<double>& y_vals, int degree) const {
        int n = x_vals.size();
        Eigen::MatrixXd X(n, degree + 1);
        Eigen::VectorXd Y(n);

        for (int i = 0; i < n; i++) {
            Y(i) = y_vals[i];
            for (int j = 0; j <= degree; j++) {
                X(i, j) = std::pow(x_vals[i], j);
            }
        }
        return X.bdcSvd(Eigen::ComputeThinU | Eigen::ComputeThinV).solve(Y);
    }

    void topic_callback(const sensor_msgs::msg::PointCloud2::SharedPtr msg) const {
        std::vector<double> left_x, left_y;
        std::vector<double> right_x, right_y;

        sensor_msgs::PointCloud2ConstIterator<float> iter_x(*msg, "x");
        sensor_msgs::PointCloud2ConstIterator<float> iter_y(*msg, "y");
        sensor_msgs::PointCloud2ConstIterator<float> iter_z(*msg, "z");
        sensor_msgs::PointCloud2ConstIterator<float> iter_i(*msg, "intensity");

        const float GROUND_Z = -0.48; 
        // 2 metre ileride zemin hafif eğimli olabilir diye toleransı biraz artırdım
        const float MAX_HEIGHT = 0.05; 
        
        // ŞİDDETİ DÜŞÜRDÜK: Sarı noktaları kaçırmamak için 80.0 yaptık
        const float INT_THRESH = 80.0; 

        for (; iter_x != iter_x.end(); ++iter_x, ++iter_y, ++iter_z, ++iter_i) {
            float x = *iter_x;
            float y = *iter_y;
            float z = *iter_z;
            float intensity = *iter_i;

            // MESAFE GÜNCELLENDİ: Arabanın 1.5 metre ilerisinden başlayıp 10 metreye kadar bakacak
            if (x > 1.5 && x < 10.0) { 
                if (z > (GROUND_Z - 0.08) && z < (GROUND_Z + MAX_HEIGHT)) {
                    if (intensity > INT_THRESH) {
                        
                        // Y KORİDORU: Şeritler arası biraz genişse yakalaması için y aralığı 0.8 - 3.0 yapıldı
                        if (y > 0.8 && y < 3.0) {
                            left_x.push_back(x);
                            left_y.push_back(y);
                        } 
                        else if (y < -0.8 && y > -3.0) {
                            right_x.push_back(x);
                            right_y.push_back(y);
                        }
                    }
                }
            }
        }

        visualization_msgs::msg::MarkerArray marker_array;
        Eigen::VectorXd left_coeffs, right_coeffs;
        bool has_left = false, has_right = false;

        // NOKTA SINIRI DÜŞÜRÜLDÜ: Kesik şeritleri görebilmesi için sadece 10 nokta yetecek!
        if (left_x.size() > 10) { 
            left_coeffs = polyfit(left_x, left_y, 1); 
            has_left = true;
            
            visualization_msgs::msg::Marker left_line;
            left_line.header.frame_id = msg->header.frame_id;
            left_line.header.stamp = this->now();
            left_line.ns = "left_lane";
            left_line.id = 1;
            left_line.type = visualization_msgs::msg::Marker::LINE_STRIP; 
            left_line.action = visualization_msgs::msg::Marker::ADD;
            left_line.scale.x = 0.05; 
            left_line.color.r = 0.0; left_line.color.g = 1.0; left_line.color.b = 0.0; left_line.color.a = 1.0; 

            for (double x = 1.5; x <= 10.0; x += 0.2) {
                geometry_msgs::msg::Point p;
                p.x = x;
                p.y = left_coeffs[0] + left_coeffs[1]*x; 
                p.z = GROUND_Z;
                left_line.points.push_back(p);
            }
            marker_array.markers.push_back(left_line);
        }

        if (right_x.size() > 10) {
            right_coeffs = polyfit(right_x, right_y, 1);
            has_right = true;
            
            visualization_msgs::msg::Marker right_line;
            right_line.header.frame_id = msg->header.frame_id;
            right_line.header.stamp = this->now();
            right_line.ns = "right_lane";
            right_line.id = 2;
            right_line.type = visualization_msgs::msg::Marker::LINE_STRIP;
            right_line.action = visualization_msgs::msg::Marker::ADD;
            right_line.scale.x = 0.05; 
            right_line.color.r = 1.0; right_line.color.g = 0.0; right_line.color.b = 0.0; right_line.color.a = 1.0; 

            for (double x = 1.5; x <= 10.0; x += 0.2) {
                geometry_msgs::msg::Point p;
                p.x = x;
                p.y = right_coeffs[0] + right_coeffs[1]*x; 
                p.z = GROUND_Z;
                right_line.points.push_back(p);
            }
            marker_array.markers.push_back(right_line);
        }

        if (has_left && has_right) {
            visualization_msgs::msg::Marker center_line;
            center_line.header.frame_id = msg->header.frame_id;
            center_line.header.stamp = this->now();
            center_line.ns = "center_trajectory";
            center_line.id = 3;
            center_line.type = visualization_msgs::msg::Marker::LINE_STRIP;
            center_line.action = visualization_msgs::msg::Marker::ADD;
            center_line.scale.x = 0.1; 
            center_line.color.r = 0.0; center_line.color.g = 0.5; center_line.color.b = 1.0; center_line.color.a = 1.0; 

            for (double x = 1.5; x <= 10.0; x += 0.2) {
                geometry_msgs::msg::Point p;
                p.x = x;
                p.y = ((left_coeffs[0] + left_coeffs[1]*x) + (right_coeffs[0] + right_coeffs[1]*x)) / 2.0; 
                p.z = GROUND_Z;
                center_line.points.push_back(p);
            }
            marker_array.markers.push_back(center_line);

            double measure_distance_x = 3.0; 
            double w_y_left = left_coeffs[0] + left_coeffs[1]*measure_distance_x;
            double w_y_right = right_coeffs[0] + right_coeffs[1]*measure_distance_x;
            double lane_width = std::abs(w_y_left - w_y_right);

            visualization_msgs::msg::Marker ruler_line;
            ruler_line.header.frame_id = msg->header.frame_id;
            ruler_line.header.stamp = this->now();
            ruler_line.ns = "measurement";
            ruler_line.id = 4;
            ruler_line.type = visualization_msgs::msg::Marker::LINE_STRIP;
            ruler_line.action = visualization_msgs::msg::Marker::ADD;
            ruler_line.scale.x = 0.06; 
            ruler_line.color.r = 1.0; ruler_line.color.g = 1.0; ruler_line.color.b = 0.0; ruler_line.color.a = 0.8; 
            
            geometry_msgs::msg::Point p1, p2;
            p1.x = measure_distance_x; p1.y = w_y_left; p1.z = GROUND_Z;
            p2.x = measure_distance_x; p2.y = w_y_right; p2.z = GROUND_Z;
            ruler_line.points.push_back(p1);
            ruler_line.points.push_back(p2);
            marker_array.markers.push_back(ruler_line);

            visualization_msgs::msg::Marker text_marker;
            text_marker.header.frame_id = msg->header.frame_id;
            text_marker.header.stamp = this->now();
            text_marker.ns = "measurement_text";
            text_marker.id = 5;
            text_marker.type = visualization_msgs::msg::Marker::TEXT_VIEW_FACING;
            text_marker.action = visualization_msgs::msg::Marker::ADD;
            
            text_marker.pose.position.x = measure_distance_x;
            text_marker.pose.position.y = (w_y_left + w_y_right) / 2.0; 
            text_marker.pose.position.z = GROUND_Z + 0.6; 
            text_marker.scale.z = 0.35; 
            text_marker.color.r = 1.0; text_marker.color.g = 1.0; text_marker.color.b = 1.0; text_marker.color.a = 1.0; 
            
            char buffer[50];
            snprintf(buffer, sizeof(buffer), "Genislik: %.2f m", lane_width);
            text_marker.text = buffer;
            marker_array.markers.push_back(text_marker);
        }

        pub_->publish(marker_array);
    }

    rclcpp::Subscription<sensor_msgs::msg::PointCloud2>::SharedPtr sub_;
    rclcpp::Publisher<visualization_msgs::msg::MarkerArray>::SharedPtr pub_;
};

int main(int argc, char * argv[]) {
    rclcpp::init(argc, argv);
    rclcpp::spin(std::make_shared<LaneMonitor>());
    rclcpp::shutdown();
    return 0;
}
