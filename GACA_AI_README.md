# GACA AI Co-Pilot — Kullanım Rehberi

## 🚀 Kurulum

### 1. Dosyalar
İki dosya **aynı klasörde** olmalı:
- `launcher.py` (güncel sürüm)
- `gaca_ai.py`

```bash
araç/
├── launcher.py
├── gaca_ai.py
├── main.py
├── ikili.py
├── ...
```

### 2. Ollama Kurulumu
Eğer daha önce kurmadıysan:

```bash
# Ollama kur (Linux):
curl https://ollama.ai/install.sh | sh

# llama3 modelini indir (~4.7 GB, ilk seferlik):
ollama pull llama3
```

### 3. Ollama Servisini Başlat
**Her makinayı açtığında** veya launcher'ı açmadan önce:

```bash
ollama serve
```

Bu komut terminal'i işgal eder — arka planda çalışır durur. 
Başarılı olursa şunu göreceksin:
```
Ollama is running
```

Alternatif: Arka planda başlat:
```bash
ollama serve &
```

---

## 📱 Kullanım

### Launcher'ı Aç
```bash
python3 launcher.py
```

Sağ sütunda **"AI CO-PILOT AĞI (LLM)"** panelini göreceksin:

```
AI CO-PILOT AĞI (LLM)                    dataset: 0
┌─────────────────────────────────────────────────┐
│ Sistem hazır. Soru yaz veya 'Kısa Durum'...    │
└─────────────────────────────────────────────────┘
[ Okbi, sor...                  ] [Sor] [Kısa Durum]
```

### İlk Test
1. **"Kısa Durum"** butonuna bas
2. Log'da göreceksin:
   ```
   ► Kısa Durum Analizi
   ⏱ LLM düşünüyor... (10-20sn sürebilir)
   ```
3. Eğer **Ollama kapalıysa**:
   ```
   ❌ Ollama servisi kapalı. Terminal'de 'ollama serve' çalıştırın.
   ```
   → Yeni terminal aç: `ollama serve`

4. Eğer **GPS verisi yoksa**:
   ```
   ⚠ Henüz GPS verisi yok. İlk önce 'KAYIT MODU' veya 'OTONOM SÜRÜŞ' başlatın.
   ```
   → Sol sütunda "KAYIT MODU" butonuna bas, birkaç saniye bekle.

5. **Başarılı olursa** (10-15 saniye sonra):
   ```
   ◆ Araç 41.0151,28.9795'te ~5 saniye durağan, yön 180°, IMU sabit.
   ```

### Serbest Soru-Cevap
Input kutusuna yaz ve **Enter** bas veya **Sor** butonuna tıkla:

**Örnek sorular:**
- `araç ne durumda?`
- `en çok nerede durdu?`
- `son 10 saniyede hız değişimi nasıl?`
- `heading stable mi yoksa dönüyor mu?`

Cevap log penceresine mor renkle (`◆`) yazılır.

---

## 🤖 Arka Plan Dataset Üretimi

Launcher açıldığında otomatik başlar, **her 15 saniyede bir:**
1. Tüm GPS/IMU verilerini snapshot'lar
2. LLM'e özetletir
3. `gaca_finetune_dataset.jsonl` dosyasına JSONL formatında ekler

Sağ üstteki `dataset: N` sayacı büyüdükçe dosya büyür.

### Dataset Kontrolü
```bash
# Kaç satır var?
wc -l gaca_finetune_dataset.jsonl

# Son 3 örneği oku:
tail -3 gaca_finetune_dataset.jsonl | jq .
```

Her satır şu formatta:
```json
{
  "instruction": "Bu telemetriye bakarak aracın şu anki durumunu tek cümlede özetle.",
  "input": "{...tüm GPS/IMU/engel verileri...}",
  "output": "Araç 41.0151,28.9795'te durağan, IMU stabil, engel yok.",
  "meta": {
    "tarih": "2026-04-23T17:20:15",
    "etiket": "otomatik_telemetri",
    "arac": "GACA"
  }
}
```

Bu format **Ollama Modelfile** ve **LoRA/QLoRA** ile doğrudan uyumlu.

---

## 🐛 Sorun Giderme

### "gaca_ai modülü yok"
→ `gaca_ai.py` ve `launcher.py` aynı klasörde değil. İkisini de aynı yere koy.

### "Ollama servisi kapalı"
→ Terminal'de:
```bash
# Çalışıyor mu kontrol et:
curl http://localhost:11434/api/tags

# Kapalıysa başlat:
ollama serve
```

### "Henüz GPS verisi yok"
→ Sol sütundaki **"KAYIT MODU"** veya **"OTONOM SÜRÜŞ"** butonuna bas.
Bu butonlar `ikili.py` veya `main.py`'yi çalıştırır — bunlar GPS verilerini `surekli_gps_kayit_*.csv` dosyasına yazar.

### "Connection refused [Errno 111]"
→ Ollama hiç kurulmamış veya başlatılmamış:
```bash
# Kur:
curl https://ollama.ai/install.sh | sh

# Başlat:
ollama serve
```

### Thread donuyor gibi
→ Ollama ilk sorguda model yükler (~5-10sn). Sonraki sorgular daha hızlı (~3-5sn).

---

## 📊 Fine-Tune Aşamasına Geçmek

**500-1000 örnek** topladıktan sonra:

### Ollama Modelfile ile
```bash
# Modelfile oluştur:
cat > Modelfile <<EOF
FROM llama3
ADAPTER ./gaca_finetune_dataset.jsonl
PARAMETER temperature 0.3
SYSTEM Sen GACA insansız kara aracının beynisin. Türkçe ve teknik cevap ver.
EOF

# Fine-tune edilmiş modeli oluştur:
ollama create gaca-tuned -f Modelfile
```

Sonra `gaca_ai.py` içinde `MODEL_NAME = "gaca-tuned"` yap.

### LoRA/Unsloth ile
JSONL dosyasını Alpaca formatı olarak kabul eden herhangi bir LoRA pipeline'ına ver.

---

## 💡 İpuçları

- **Kısa Durum**: Hızlı durum kontrolü → tek cümle (~5sn)
- **Serbest Soru**: Detaylı analiz → paragraf (~15sn)
- **Dataset**: Arka planda sessizce büyür, Ollama kapalıysa durur
- **Sayaç**: `dataset: N` → her 15sn'de +1 artar (GPS/IMU verisi varsa)

---

## 📝 Not

- Ollama ilk çalıştırmada model'i RAM'e yükler (~5-10sn gecikme).
- Sonraki sorgular çok daha hızlı (~3-5sn).
- GPU varsa daha hızlı, yoksa CPU'da da çalışır (yavaş).
- Launcher kapatınca dataset thread'i durur, dosya güvenle kapanır.
