#!/bin/bash
# GACA Araç Kontrol Sistemi - Gelişmiş Kurulum Scripti (v2.0)
# Sistem güvenliği (PEP 668) ve sanal ortam (venv) destekli

set -e  # Hata olursa dur

# --- Ultra Tasarım Renk Paleti ---
GREEN='\033[1;32m'
BLUE='\033[1;34m'
CYAN='\033[1;36m'
YELLOW='\033[1;33m'
RED='\033[1;31m'
NC='\033[0m' # Renk sıfırlama

echo -e "${CYAN}==========================================${NC}"
echo -e "${GREEN}   GACA KONTROL SİSTEMİ KURULUMU BAŞLIYOR   ${NC}"
echo -e "${CYAN}==========================================${NC}\n"

# 1. Sistem paketleri
echo -e "${BLUE}[1/6] Sistem paketleri güncelleniyor...${NC}"
sudo apt update

echo -e "\n${BLUE}[2/6] Sistem bağımlılıkları kuruluyor...${NC}"
# venv paketi (python3-venv) listeye eklendi
sudo apt install -y \
    python3-pip \
    python3-venv \
    python3-pyqt5 \
    python3-serial \
    python3-opencv \
    python3-numpy \
    python3-requests

# 2. Sanal Ortam (Virtual Environment) Kurulumu
echo -e "\n${BLUE}[3/6] Python sanal ortamı (venv) hazırlanıyor...${NC}"
echo -e "${YELLOW}Not: Apt paketlerini (OpenCV/QGIS) kullanabilmek için '--system-site-packages' aktif edildi.${NC}"

VENV_DIR="gaca_env"

if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv --system-site-packages $VENV_DIR
    echo -e "${GREEN}✓ Sanal ortam oluşturuldu: $VENV_DIR${NC}"
else
    echo -e "${GREEN}✓ Sanal ortam zaten mevcut: $VENV_DIR${NC}"
fi

# Sanal ortamı aktif et
source $VENV_DIR/bin/activate

# 3. Python kütüphaneleri (pip)
echo -e "\n${BLUE}[4/6] Pip kütüphaneleri sanal ortama kuruluyor...${NC}"
pip install --upgrade pymavlink requests
echo -e "${GREEN}✓ Pip paketleri başarıyla kuruldu.${NC}"

# 4. QGIS (opsiyonel - ikili.py için)
echo -e "\n${BLUE}[5/6] QGIS Kurulumu (ikili.py için gerekli)${NC}"
read -p "QGIS kurmak ister misiniz? (e/h): " qgis_cevap
if [[ "$qgis_cevap" == "e" || "$qgis_cevap" == "E" ]]; then
    sudo apt install -y qgis python3-qgis
    echo -e "${GREEN}✓ QGIS kuruldu${NC}"
else
    echo -e "${YELLOW}⊘ QGIS atlandı (ikili.py tam çalışmayabilir)${NC}"
fi

# 5. Ollama (AI için)
echo -e "\n${BLUE}[6/6] Ollama Kurulumu (AI özellikleri için)${NC}"
if command -v ollama &> /dev/null; then
    echo -e "${GREEN}✓ Ollama zaten kurulu${NC}"
else
    read -p "Ollama kurmak ister misiniz? (e/h): " ollama_cevap
    if [[ "$ollama_cevap" == "e" || "$ollama_cevap" == "E" ]]; then
        curl -fsSL https://ollama.ai/install.sh | sh
        echo -e "${GREEN}✓ Ollama kuruldu${NC}"
        
        # llama3 modelini indir
        echo -e "${YELLOW}llama3 modeli yaklaşık 4.7 GB boyutundadır.${NC}"
        read -p "llama3 modelini indirmek ister misiniz? (e/h): " model_cevap
        if [[ "$model_cevap" == "e" || "$model_cevap" == "E" ]]; then
            ollama pull llama3
            echo -e "${GREEN}✓ llama3 modeli indirildi${NC}"
        fi
    else
        echo -e "${YELLOW}⊘ Ollama atlandı (AI özellikleri çalışmayacak)${NC}"
    fi
fi

# Kurulum Sonu Bilgilendirme
echo -e "\n${CYAN}==========================================${NC}"
echo -e "${GREEN}✓ KURULUM BAŞARIYLA TAMAMLANDI${NC}"
echo -e "${CYAN}==========================================${NC}\n"

echo -e "${YELLOW}Sistemi çalıştırmak için önce sanal ortamı aktif etmelisiniz:${NC}"
echo -e "  ${GREEN}source $VENV_DIR/bin/activate${NC}"
echo -e "  ${GREEN}python3 launcher.py${NC}\n"

echo -e "${YELLOW}AI özellikleriyle birlikte çalıştırmak için:${NC}"
echo -e "  ${GREEN}ollama serve &${NC}"
echo -e "  ${GREEN}source $VENV_DIR/bin/activate${NC}"
echo -e "  ${GREEN}python3 launcher.py${NC}\n"