cmake_minimum_required(VERSION 3.10)
project(RobotaksiMerkezi)

# C++17 standartlarını kullanıyoruz
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)
set(CMAKE_AUTOUIC ON)

# Qt5'in arayüz ve ağ kütüphanelerini bul
find_package(Qt5 COMPONENTS Widgets Network REQUIRED)

# Executable dosyamızı main.cpp'den oluştur
add_executable(RobotaksiMerkezi main.cpp)

# Gerekli Qt kütüphanelerini projeye bağla
target_link_libraries(RobotaksiMerkezi Qt5::Widgets Qt5::Network)
