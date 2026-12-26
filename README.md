# LaAI

**LaAI**, tamamen yerel ve çevrimdışı (offline) çalışan, kaynak doğrulamalı bir belge ve kaynak kod asistanıdır. [Ollama](https://ollama.com/) üzerinde çalışan yerel büyük dil modelleri (LLM) ve vektör (embedding) modelleri kullanarak **yalnızca yüklenen belgelere dayanarak** yanıt üretir ve her bilginin tam kaynağını (dosya adı + sayfa/satır/slayt/bölüm) gösterir.

---

## Öne Çıkan Özellikler

- **Tamamen Yerel ve Gizli:** Tüm çıkarım ve indeksleme işlemleri kendi bilgisayarınızda çalışır. Uygulama yalnızca `127.0.0.1` üzerinden erişilebilir ve Ollama sunucusu `OLLAMA_NO_CLOUD=1` ile başlatılır; çalışma sırasında internete veri gönderilmez.
- **Hibrit Arama Motoru:** BGE-M3 vektör benzerliği ile Türkçe karakter normalizasyonu ve `camelCase` parçalama destekli tam metin aramasını SQLite üzerinde birleştirir.
- **Denetlenmiş Kaynak Gösterimi:** Modelin ürettiği kaynak referansları, gerçekten okunan belge parçalarına karşı doğrulanır. Arayüzde kaynağa tıklandığında ilgili sayfa, satır aralığı veya görsel doğrudan açılır.
- **Doğruluk ve Çelişki Kontrolleri:**
  - Cevapta belgelerde birebir geçmeyen bir sayı tespit edilirse kullanıcıya uyarı gösterilir.
  - İlk aramada yeterli veya sorulan varlığa uygun yanıt bulunamazsa otomatik olarak daha geniş ikinci bir arama yapılır.
  - Farklı belgelerde aynı değer için çelişkili ifadeler varsa yanıt sonrasında çelişki uyarısı üretilir.
- **Arka Plan Görsel & Kod Zenginleştirme:** Taranmış PDF sayfaları, grafikler, şemalar ve resimler görsel destekli dil modeliyle yazıya dökülür; kaynak kod parçaları aranabilir özetlerle zenginleştirilir. Kullanıcı soru sorduğunda arka plan işi otomatik duraklatılır ve öncelik soruya verilir.
- **Derin Düşün (Deep Think) Modu:** Çoklu belge karşılaştırmaları ve karmaşık teknik sorular için bağlam penceresini genişletir ve adım adım muhakeme (thinking) modunu etkinleştirir.
- **Güvenli Dosya Yönetimi:** Arayüzden silinen veya üzerine yazılan dosyalar kalıcı olarak yok edilmez, `veri/silinenler/` klasörüne zaman damgasıyla yedeklenir.

---

## Sistem Gereksinimleri

| Bileşen | Gereksinim |
| :--- | :--- |
| **İşletim Sistemi** | Windows 10/11 (tek tık başlatma destekli), Linux veya macOS |
| **Python** | Python **3.11+** (Python 3.14 ile test edilmiştir) |
| **Ollama** | Kurulu ve sistem `PATH` değişkeninde erişilebilir olmalı |
| **GPU (Önerilen)** | En az **8 GB VRAM** destekli NVIDIA GPU (`qwen3.5:9b`, 64K bağlam ve `q8_0` KV cache ile ~7.6 GB VRAM kullanır) |
| **RAM** | En az **16 GB** (vektör modeli `bge-m3`, GPU belleğini korumak için CPU üzerinde çalışır) |
| **Disk Alanı** | Modeller için ~8–10 GB boş alan + yüklenecek belgeler ve SQLite indeksi |

> [!NOTE]
> NVIDIA GPU bulunmayan sistemlerde model CPU üzerinde çalışabilir; ancak yanıt süreleri ve arka plan görsel çözümleme süresi belirgin şekilde uzar. Daha düşük VRAM'e sahip ekran kartları için `laai/config.py` üzerinden daha küçük bir model veya daha dar bağlam (`BAGLAM`) seçilebilir.

---

## Kurulum

### 1. Ollama Kurulumu

Sisteminizde Ollama'nın kurulu olması gerekir:

- **Windows (winget):**
  ```powershell
  winget install --id Ollama.Ollama
  ```
- **Diğer platformlar:** [ollama.com/download](https://ollama.com/download) adresinden işletim sisteminize uygun kurulum paketini indirip kurun.

Kurulumun ve `PATH` erişiminin doğru olduğunu doğrulayın:

```bash
ollama --version
```

### 2. Gerekli Modellerin İndirilmesi

İnternet bağlantısı yalnızca modellerin ilk indirilmesi için gereklidir. Varsayılan yapılandırmada kullanılan sohbet ve vektör modellerini indirin:

```bash
ollama pull qwen3.5:9b
ollama pull bge-m3
```

Modellerin başarıyla indirildiğini kontrol edin:

```bash
ollama list
```

Listede `qwen3.5:9b` ve `bge-m3` modellerinin görünmesi gerekir.

### 3. Projenin Kurulması

Depoyu klonlayın, sanal ortam (virtual environment) oluşturun ve Python bağımlılıklarını yükleyin:

**Windows (PowerShell / CMD):**
```powershell
git clone <repo-url>
cd LaAI
python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Linux / macOS:**
```bash
git clone <repo-url>
cd LaAI
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
```

---

## Kullanım

### Başlatma

- **Windows (Hızlı Başlatma):** Proje kök dizinindeki `LaAI.bat` dosyasına çift tıklayın.
- **Komut Satırı (Tüm Platformlar):**
  ```bash
  # Windows
  .venv\Scripts\python.exe -m laai

  # Linux / macOS
  .venv/bin/python -m laai
  ```
- Tarayıcıyı otomatik açmadan yalnızca sunucuyu başlatmak için `--tarayicisiz` parametresini kullanabilirsiniz:
  ```bash
  .venv\Scripts\python.exe -m laai --tarayicisiz
  ```

Uygulama başlatıldığında:
1. Kendi yerel Ollama örneğini `127.0.0.1:11435` portunda (Flash Attention ve `q8_0` KV cache etkin şekilde) başlatır.
2. Gerekli modellerin yüklü olduğunu doğrular ve ilk sorguda gecikme olmaması için modelleri belleğe ön-yükler.
3. Web arayüzünü **`http://127.0.0.1:8760`** adresinde açar.

### Belge Yükleme ve Sorgulama

1. Arayüzün sol panelinden dosya/klasör yükleyin veya dosyalarınızı doğrudan proje içindeki `belgeler/` klasörüne kopyalayın. Alt klasörler desteklenir; klasör ve dosya adları arama puanlamasında kullanılır.
2. Dosyanın durumu **"Hazır"** olduğunda soru sorabilirsiniz. Görsellerin ve kodların ayrıntılı arka plan analizi sürerken de soru sorabilirsiniz; uygulama kaldığı yerden sonraki açılışta devam eder.
3. Birden fazla dosyayı karşılaştıran veya karmaşık teknik sorularda **Derin Düşün** seçeneğini aktif edin.
4. Uygulamayı kapatmak için terminal penceresini kapatın veya `Ctrl+C` tuşlarına basın.

---

## Desteklenen Dosya Biçimleri

| Kategori | Uzantılar |
| :--- | :--- |
| **Ofis & Teknik Belgeler** | `.pdf` (metin, taranmış sayfa ve grafikler dahil), `.docx`, `.pptx`, `.xlsx`, `.xlsm`, `.ork` (OpenRocket) |
| **Tablo** | `.csv`, `.tsv` |
| **Görseller** | `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp` |
| **Düz Metin** | `.txt`, `.md`, `.log`, `.rst` |
| **Kaynak Kod & Yapılandırma** | `.py`, `.c`, `.cpp`, `.cc`, `.h`, `.hpp`, `.ino`, `.cs`, `.xaml`, `.js`, `.ts`, `.java`, `.rs`, `.go`, `.kt`, `.m`, `.html`, `.css`, `.xml`, `.json`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, `.sql`, `.sh`, `.bat`, `.ps1`, `.ui`, `.qml` |

- Eski ikili ofis biçimleri (`.doc`, `.xls`) ve CAD dosyaları (`.dwg`, `.step`) doğrudan okunmaz; modern ofis biçimlerine veya PDF'e dönüştürülerek yüklenmelidir.
- OpenRocket (`.ork`) dosyalarından simülasyon sonuçlarının okunabilmesi için dosyanın simülasyon çalıştırıldıktan sonra kaydedilmiş olması gerekir.

---

## Yapılandırma

Tüm temel ayarlar [`laai/config.py`](laai/config.py) dosyasında toplanmıştır:

- **Modeller:** `SOHBET_MODELI` (varsayılan `qwen3.5:9b`), `VEKTOR_MODELI` (varsayılan `bge-m3`)
- **Bağlam ve Performans:** `BAGLAM` (`65536`), `HIZLI_KARAKTER`, `IKINCI_KARAKTER`, `DERIN_KARAKTER`, `EN_COK_GORSEL`
- **Ağ Portları:** `ARAYUZ_ADRES` (`127.0.0.1`), `ARAYUZ_KAPI` (`8760`), `OLLAMA_ADRES` (`127.0.0.1:11435`)
- **Alan Özelleştirmesi:**
  - `ES_ADLAR`: Belgelerinizde aynı kavram için kullanılan eş anlamlı terimler.
  - `KARISMAYACAKLAR`: Birbirine karıştırılmaması gereken alt sistem veya kavram grupları.
- **Ortam Değişkenleri:**
  - `LAAI_BELGELER`: Belgelerin okunacağı özel klasör yolu (varsayılan `./belgeler`)
  - `LAAI_VERI`: Veritabanı ve günlüklerin tutulacağı özel klasör yolu (varsayılan `./veri`)

---

## Proje Yapısı

```text
LaAI/
├── laai/
│   ├── __init__.py
│   ├── __main__.py        # Uygulama giriş noktası (Ollama + FastAPI başlatıcı)
│   ├── config.py          # Model, bağlam, port ve alan yapılandırmaları
│   ├── ollama.py          # Yerel Ollama HTTP istemcisi ve süreç yönetimi
│   ├── readers.py         # PDF, Office, .ork, görsel ve kod okuyucuları
│   ├── store.py           # SQLite vektör + tam metin arama deposu
│   ├── indexer.py         # Dosya izleyici ve arka plan görsel/kod zenginleştirici
│   ├── qa.py              # Soru-cevap, kaynak doğrulama ve çelişki denetimi
│   ├── server.py          # Yerel FastAPI sunucusu ve HTTP/NDJSON API
│   └── web/
│       └── index.html     # Tek sayfalık web arayüzü
├── tests/
│   └── test_laai.py       # Otomatik birim ve entegrasyon testleri
├── docs/
│   └── tasarim.md         # Mimari tasarım notları
├── belgeler/              # Yüklenen belgeler (Git tarafından yoksayılır)
├── veri/                  # SQLite veritabanı, loglar ve yedekler (Git tarafından yoksayılır)
├── LaAI.bat               # Windows hızlı başlatıcı
├── requirements.txt       # Python bağımlılıkları
└── README.md
```

Mimari kararlar ve akış detayları için [`docs/tasarim.md`](docs/tasarim.md) dosyasına bakabilirsiniz.

---

## Testler

Test paketini çalıştırmak için:

```bash
# Windows
.venv\Scripts\python.exe -m pytest

# Linux / macOS
.venv/bin/python -m pytest
```

---

## Sorun Giderme

- **"Ollama bulunamadı" hatası:** Ollama kurulu değilse kurun ve terminalde `ollama --version` komutunun çalıştığından emin olun (gerekirse terminali yeniden başlatın).
- **"Eksik model" hatası:** İnternet bağlıyken `ollama pull qwen3.5:9b` ve `ollama pull bge-m3` komutlarını çalıştırın.
- **Yanıtlar çok yavaş / GPU kullanılmıyor uyarısı:** Ekran kartı sürücülerinizin güncel olduğundan emin olun. Windows'ta Ollama GPU desteğini yenilemek için `winget install --id Ollama.Ollama --force` komutunu çalıştırıp uygulamayı yeniden başlatın.
- **Ollama başlatma hatası:** Ayrıntılı günlükler için `veri/ollama.log` dosyasını inceleyin.
- **Veritabanını sıfırlama:** Uygulama kapalıyken `veri/laai.db` dosyasını silin; sonraki açılışta `belgeler/` klasöründeki tüm dosyalar sıfırdan indekslenir.
