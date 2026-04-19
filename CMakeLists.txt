cmake_minimum_required(VERSION 3.10)
project(OtonomAracKontrol)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED True)

find_package(ZED REQUIRED)
find_package(OpenCV REQUIRED)
find_package(Threads REQUIRED)
find_package(Boost REQUIRED COMPONENTS system)
find_package(CUDA REQUIRED)

# CUDA kütüphane yollarını sisteme ekle
link_directories(/usr/local/cuda/lib64)

set(ASYNC_TCP_INCLUDE_DIR ${CMAKE_CURRENT_SOURCE_DIR})

# Hedefleri derleme fonksiyonu (Tekrarı önlemek için)
macro(setup_app_target APP_NAME SOURCE_FILE)
    add_executable(${APP_NAME} ${SOURCE_FILE})
    target_link_libraries(${APP_NAME} PRIVATE
        ${ZED_LIBRARIES}
        ${OpenCV_LIBS}
        Threads::Threads
        ${CUDA_LIBRARIES}
        cuda
        cudart
    )
    target_include_directories(${APP_NAME} PRIVATE
        ${ZED_INCLUDE_DIRS}
        ${OpenCV_INCLUDE_DIRS}
        ${CUDA_INCLUDE_DIRS}
        ${ASYNC_TCP_INCLUDE_DIR}
    )
endmacro()

setup_app_target(engel_app engel.cpp)
setup_app_target(serit720_app serit720.cpp)
setup_app_target(karar_app karar.cpp)
