/*
 * gps.cpp
 * * Otonom Araç Waypoint Takip Uygulaması
 * * Görev: log_clean.csv'deki rotayı okur, MAVSDK ile seri porttan anlık
 * konum/yönelim alır ve Boost.Asio (TCP) ile direksiyon komutlarını
 * gönderir. OpenCV ile rotayı ve aracın durumunu görselleştirir.
 */

#include <iostream>
#include <vector>
#include <string>
#include <fstream>
#include <sstream>
#include <cmath>
#include <thread>
#include <chrono>
#include <iomanip>
#include <atomic>
#include <exception>
#include <future> // MAVSDK v3 sistem beklemesi için eklendi

// Gerekli Kütüphaneler
#include <boost/asio.hpp>
#include <opencv2/opencv.hpp>
#include <mavsdk/mavsdk.h>
#include <mavsdk/plugins/telemetry/telemetry.h>

// Kısayollar
using boost::asio::ip::tcp;
using namespace mavsdk;

// Pi sayısı
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

// --- Veri Yapıları ---

// CSV'den okunan bir yol noktası
struct Waypoint { 
    double lat, lon, heading; 
};

// --- Global Atomik Değişkenler (Thread-safe) ---
// MAVLink thread'i bu değişkenleri yazar, main thread'i okur.
std::atomic<double> current_lat(0.0);
std::atomic<double> current_lon(0.0);
std::atomic<float> current_heading(0.0);
std::atomic<bool> data_ready(false); // İlk MAVLink verisi geldi mi?


// --- Yardımcı Fonksiyonlar ---

/**
 * @brief İki GPS noktası arasındaki mesafeyi (metre) Haversine formülü ile hesaplar.
 */
double haversine(double lat1, double lon1, double lat2, double lon2) {
    const double R = 6371000.0; // Dünya yarıçapı (metre)
    double phi1 = lat1 * M_PI / 180.0;
    double phi2 = lat2 * M_PI / 180.0;
    double d_phi = (lat2 - lat1) * M_PI / 180.0;
    double d_lambda = (lon2 - lon1) * M_PI / 180.0;
    double a = std::sin(d_phi / 2) * std::sin(d_phi / 2) +
               std::cos(phi1) * std::cos(phi2) *
               std::sin(d_lambda / 2) * std::sin(d_lambda / 2);
    double c = 2 * std::atan2(std::sqrt(a), std::sqrt(1 - a));
    return R * c;
}

/**
 * @brief Anlık durum ve hedefe göre direksiyon açısını (0-200) hesaplar.
 */
int calculate_steering_smooth(double lat, double lon, double heading, double target_lat, double target_lon, int idx) {
    // 1. Hedef Yönelim (Target Bearing) Hesabı
    double y = std::sin((target_lon - lon) * M_PI / 180.0) * std::cos(target_lat * M_PI / 180.0);
    double x = std::cos(lat * M_PI / 180.0) * std::sin(target_lat * M_PI / 180.0) -
               std::sin(lat * M_PI / 180.0) * std::cos(target_lat * M_PI / 180.0) * std::cos((target_lon - lon) * M_PI / 180.0);
    // atan2(y, x) -> radyan'dan derece'ye çevir ve 0-360 aralığına al
    double target_bearing = std::fmod((std::atan2(y, x) * 180.0 / M_PI + 360.0), 360.0);

    // 2. Farkı Hesapla (Hedef Yönelim - Mevcut Yönelim)
    double diff = target_bearing - heading;
    // Farkı -180 ile +180 arasına sıkıştır (en kısa yolu bul)
    if (diff > 180.0) diff -= 360.0;
    if (diff < -180.0) diff += 360.0;

    // 3. Direksiyon Değerine Çevir
    double max_angle = (idx < 5) ? 24.0 : 54.0; // İlk 5 noktada daha yumuşak
    double angle_ratio = std::max(-1.0, std::min(1.0, diff / max_angle)); // -1 ile 1 arası
    int steering_val = static_cast<int>(100.0 + angle_ratio * 100.0); // 0-200 aralığı
    
    return std::max(0, std::min(200, steering_val)); // Güvenlik kilidi
}

/**
 * @brief 'log_clean.csv' dosyasından yol noktalarını okur.
 */
std::vector<Waypoint> read_waypoints(const std::string& csv_path) {
    std::vector<Waypoint> waypoints;
    std::ifstream file(csv_path);
    std::string line;
    
    // Başlık satırını atla ("latitude,longitude,heading")
    std::getline(file, line); 

    while (std::getline(file, line)) {
        std::stringstream ss(line);
        std::string cell;
        Waypoint wp;
        try {
            std::getline(ss, cell, ','); wp.lat = std::stod(cell);
            std::getline(ss, cell, ','); wp.lon = std::stod(cell);
            std::getline(ss, cell, ','); wp.heading = std::stod(cell);
            waypoints.push_back(wp);
        } catch (const std::exception& e) {
            std::cerr << "CSV okuma hatası: " << e.what() << " -> Satır: " << line << std::endl;
        }
    }
    return waypoints;
}

/**
 * @brief GPS koordinatını OpenCV harita pikseline dönüştürür.
 */
cv::Point latlon_to_xy(double lat, double lon, double lat_min, double lat_max, double lon_min, double lon_max, int img_w, int img_h) {
    int x = static_cast<int>((lon - lon_min) / (lon_max - lon_min) * img_w);
    int y = static_cast<int>((lat_max - lat) / (lat_max - lat_min) * img_h); // Y ekseni ters
    return cv::Point(x, y);
}

/**
 * @brief TCP soketine komut gönderir (Örn: "SN150\n").
 */
void send_command(boost::asio::ip::tcp::socket& socket, const std::string& cmd) {
    boost::system::error_code ec;
    boost::asio::write(socket, boost::asio::buffer(cmd), ec);
    if (ec) {
        std::cerr << "Soket yazma hatası: " << ec.message() << std::endl;
    }
    // Orijinal Python kodundaki 0.05 saniye beklemeyi uygula
    std::this_thread::sleep_for(std::chrono::milliseconds(50));
}

/**
 * @brief MAVLink (Pixhawk) dinleyici thread'i.
 * Arka planda çalışır, MAVSDK ile seri porta bağlanır ve
 * global atomik değişkenleri (current_lat, current_lon, current_heading) günceller.
 */
void mavlink_listener() {
    // MAVSDK v3 API: 'explicit' constructor için () kullan
    Mavsdk mavsdk{Mavsdk::Configuration(ComponentType::GroundStation)};
    
    // Bağlantı adresi (Linux için /dev/ttyUSB0, Windows için COMx)
    const std::string connection_url = "serial:///dev/ttyUSB0:57600"; 
    
    ConnectionResult cr = mavsdk.add_any_connection(connection_url);
    if (cr != ConnectionResult::Success) {
        std::cerr << "MAVLink (dinleyici) bağlanamadı: " << cr << std::endl;
        return;
    }

    std::cout << "[INFO] MAVLink sistemi aranıyor..." << std::endl;

    // === MAVSDK v3 API DEĞİŞİKLİĞİ: 'first_system' yok ===
    // 'subscribe_on_new_system' ile abonelik ve 'promise' ile bekleme
    
    std::promise<std::shared_ptr<System>> system_promise;
    auto system_future = system_promise.get_future();

    // Yeni sistem keşfedildiğinde çalışacak callback
    mavsdk.subscribe_on_new_system([&mavsdk, &system_promise]() {
        // 'systems()' listesindeki ilk sistemi al
        auto mav_system = mavsdk.systems().at(0);
        // Promise'i bu sistemle doldurarak bekeleyen future'ı uyandır
        system_promise.set_value(mav_system);
        std::cout << "[INFO] MAVLink sistemi bulundu (callback tetiklendi)." << std::endl;
    });

    // 60 saniye boyunca sistemin bulunmasını (promise'in dolmasını) bekle
    if (system_future.wait_for(std::chrono::seconds(60)) == std::future_status::timeout) {
        std::cerr << "MAVLink sistemi 60 saniye içinde bulunamadı." << std::endl;
        return;
    }

    // Değişken adı çakışmasını önle ('system' yerine 'mav_system')
    std::shared_ptr<System> mav_system = system_future.get();
    
    std::cout << "[INFO] MAVLink sistemi başarıyla alındı." << std::endl;

    // Telemetry'yi 'mav_system' değişkeni ile başlat
    auto telemetry = std::make_shared<Telemetry>(mav_system);
    
    // Konum verisine abone ol
    telemetry->subscribe_position([&](Telemetry::Position pos) {
        current_lat = pos.latitude_deg;
        current_lon = pos.longitude_deg;
        data_ready = true; // Ana thread'e veri hazır bilgisi ver
    });

    // Yönelim (Pusula) verisine abone ol
    telemetry->subscribe_heading([&](Telemetry::Heading heading) {
        current_heading = heading.heading_deg;
    });

    // Thread'i hayatta tut
    while (true) {
        std::this_thread::sleep_for(std::chrono::seconds(1));
    }
}


// --- ANA PROGRAM ---

int main() {
    // === Ayarlanabilir Parametreler ===
    const std::string TCP_IP = "192.168.1.126"; // İsteğinize göre güncellendi
    const int TCP_PORT = 12345;
    const std::string CSV_PATH = "log_clean.csv";
    const int LOOKAHEAD = 5;      // Kaç nokta ileriye bakılacağı
    const double TARGET_RADIUS = 1.5; // Hedefe varış yarıçapı (metre)
    const int SPEED_FORWARD = 600;
    const int SPEED_STOP = 500;
    const int STEERING_NEUTRAL = 100;

    // 1. Rota Yükleme
    auto waypoints = read_waypoints(CSV_PATH);
    if (waypoints.empty()) {
        std::cerr << "[ERROR] Waypoints boş veya " << CSV_PATH << " bulunamadı." << std::endl;
        return -1;
    }
    std::cout << "[INFO] " << waypoints.size() << " adet yol noktası yüklendi." << std::endl;

    // 2. Harita Sınırlarını Hesapla
    double lat_min = waypoints[0].lat, lat_max = waypoints[0].lat;
    double lon_min = waypoints[0].lon, lon_max = waypoints[0].lon;
    for (const auto& wp : waypoints) {
        if (wp.lat < lat_min) lat_min = wp.lat;
        if (wp.lat > lat_max) lat_max = wp.lat;
        if (wp.lon < lon_min) lon_min = wp.lon;
        if (wp.lon > lon_max) lon_max = wp.lon;
    }
    
    // 3. OpenCV Ana Haritasını Çiz (Sadece 1 kez)
    int img_w = 800, img_h = 600;
    cv::Mat map_img = cv::Mat::zeros(img_h, img_w, CV_8UC3);
    map_img.setTo(cv::Scalar(30, 30, 30)); // Koyu gri arka plan
    for (const auto& wp : waypoints) {
        cv::Point p = latlon_to_xy(wp.lat, wp.lon, lat_min, lat_max, lon_min, lon_max, img_w, img_h);
        cv::circle(map_img, p, 3, cv::Scalar(255, 255, 0), -1); // Rota (Sarı)
    }

    // 4. MAVLink Dinleyicisini Ayrı Thread'de Başlat
    std::thread mav_thread(mavlink_listener);
    mav_thread.detach(); // Ana programdan bağımsız çalışsın

    std::cout << "[INFO] MAVLink dinleyici başlatıldı. Veri bekleniyor..." << std::endl;
    while (!data_ready) {
        std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    std::cout << "[INFO] İlk MAVLink verisi alındı!" << std::endl;

    // 5. TCP Soket Bağlantısı (Boost.Asio)
    boost::asio::io_context io_context;
    tcp::socket sock(io_context);
    try {
        boost::asio::connect(sock, tcp::resolver(io_context).resolve(TCP_IP, std::to_string(TCP_PORT)));
        std::cout << "[INFO] TCP bağlantısı kuruldu: " << TCP_IP << ":" << TCP_PORT << std::endl;
    } catch (std::exception& e) {
        std::cerr << "[ERROR] TCP bağlantı hatası: " << e.what() << std::endl;
        return -1;
    }

    // 6. Aracı Harekete Geçir
    send_command(sock, "SN" + std::to_string(SPEED_FORWARD) + "\n");
    std::cout << "[INFO] İleri hız komutu (" << SPEED_FORWARD << ") gönderildi." << std::endl;

    int idx = 0; // Takip edilen anlık waypoint indeksi

    // 7. Ana Kontrol Döngüsü
    try {
        while (idx < waypoints.size()) {
            // Atomik değişkenlerden anlık veriyi çek (thread-safe)
            double lat = current_lat;
            double lon = current_lon;
            double heading = current_heading;

            // Hedef noktayı belirle
            int target_idx = std::min(idx + LOOKAHEAD, (int)waypoints.size() - 1);
            double target_lat = waypoints[target_idx].lat;
            double target_lon = waypoints[target_idx].lon;

            // Hedefe olan uzaklığı hesapla
            double dist = haversine(lat, lon, target_lat, target_lon);
            
            // Hedefe ulaşıldı mı?
            if (dist < TARGET_RADIUS) {
                std::cout << "[INFO] Nokta " << idx + 1 << " aşıldı." << std::endl;
                idx++;
                continue; // Bir sonraki noktaya geç
            }

            // Direksiyon hesabını yap
            int steering = calculate_steering_smooth(lat, lon, heading, target_lat, target_lon, idx);

            // --- 1201-1401 özel direksiyon kontrolü (Python kodundaki gibi) ---
            if (1201 <= idx && idx <= 1401) {
                if (idx < 1301) steering = 60;   // sola
                else if (idx == 1301) steering = 100; // düz
                else steering = 140;  // sağa
            }
            
            // Titreşim (Python kodundaki gibi)
            if (std::abs(steering - 100) < 2) {
                steering += (rand() % 3) - 1; // -1, 0, +1
                steering = std::max(0, std::min(200, steering));
            }

            // Komutu gönder
            send_command(sock, "SN" + std::to_string(steering) + "\n");

            // --- Debug ve Görselleştirme ---

            std::cout << std::fixed << std::setprecision(7)
                      << "[DEBUG] Konum: (" << lat << "," << lon << "), "
                      << std::setprecision(1) << "Heading: " << heading
                      << ", Hedef idx: " << target_idx
                      << ", Uzaklık: " << std::setprecision(2) << dist << "m"
                      << ", Direksiyon: " << steering << std::endl;

            // Görselleştirme (Ana haritayı kopyala)
            cv::Mat img = map_img.clone();
            cv::Point car_p = latlon_to_xy(lat, lon, lat_min, lat_max, lon_min, lon_max, img_w, img_h);
            cv::Point tgt_p = latlon_to_xy(target_lat, target_lon, lat_min, lat_max, lon_min, lon_max, img_w, img_h);

            // Aracı (Kırmızı) ve Hedefi (Yeşil) çiz
            cv::circle(img, car_p, 8, cv::Scalar(0, 0, 255), -1); // Araç (Kırmızı)
            cv::circle(img, tgt_p, 8, cv::Scalar(0, 255, 0), 2);  // Hedef (Yeşil)

            // --- Görsel Pusula ---
            // 1. Hedef Yönelim Çizgisi (Gitmesi Gereken Yer - YEŞİL)
            double y_viz = std::sin((target_lon - lon) * M_PI / 180.0) * std::cos(target_lat * M_PI / 180.0);
            double x_viz = std::cos(lat * M_PI / 180.0) * std::sin(target_lat * M_PI / 180.0) -
                           std::sin(lat * M_PI / 180.0) * std::cos(target_lat * M_PI / 180.0) * std::cos((target_lon - lon) * M_PI / 180.0);
            double target_bearing_viz = std::fmod((std::atan2(y_viz, x_viz) * 180.0 / M_PI + 360.0), 360.0);
            
            int hx_target = static_cast<int>(car_p.x + 40 * std::sin(target_bearing_viz * M_PI / 180.0));
            int hy_target = static_cast<int>(car_p.y - 40 * std::cos(target_bearing_viz * M_PI / 180.0));
            cv::line(img, car_p, cv::Point(hx_target, hy_target), cv::Scalar(0, 255, 0), 2); // Yeşil çizgi

            // 2. Mevcut Yönelim (Pusula - KIRMIZI)
            int hx = static_cast<int>(car_p.x + 30 * std::sin(heading * M_PI / 180.0));
            int hy = static_cast<int>(car_p.y - 30 * std::cos(heading * M_PI / 180.0));
            cv::line(img, car_p, cv::Point(hx, hy), cv::Scalar(0, 0, 255), 2); // Kırmızı çizgi

            cv::imshow("Araç ve Rota (C++)", img);
            if (cv::waitKey(1) == 27) { // ESC tuşu
                std::cout << "[INFO] Kullanıcı programı durdurdu (ESC)." << std::endl;
                break;
            }
        }
    } catch (const std::exception& e) {
        std::cerr << "[FATAL] Ana döngüde beklenmeyen hata: " << e.what() << std::endl;
    }

    // 8. Kapanış
    std::cout << "[INFO] Program sonlandırılıyor, araç durduruluyor." << std::endl;
    send_command(sock, "SN" + std::to_string(STEERING_NEUTRAL) + "\n");
    send_command(sock, "SN" + std::to_string(SPEED_STOP) + "\n");
    sock.close();
    cv::destroyAllWindows();

    return 0;
}
