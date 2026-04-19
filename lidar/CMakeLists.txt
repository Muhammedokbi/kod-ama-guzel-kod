cmake_minimum_required(VERSION 3.8)
project(lidar_monitor)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(visualization_msgs REQUIRED)
find_package(Eigen3 REQUIRED) # YENİ: Eigen kütüphanesi

# Engel Düğümü
add_executable(obstacle_node obstacle_monitor.cpp)
ament_target_dependencies(obstacle_node rclcpp sensor_msgs visualization_msgs)

# Şerit Düğümü
add_executable(lane_node lane_monitor.cpp)
ament_target_dependencies(lane_node rclcpp sensor_msgs visualization_msgs)
# YENİ: Eigen'i lane_node'a bağla
target_link_libraries(lane_node Eigen3::Eigen)

install(TARGETS
  obstacle_node
  lane_node
  DESTINATION lib/${PROJECT_NAME})

ament_package()
