"""Ayarlar. Değiştirmek istediğin her şey burada."""
import os
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
BELGELER = Path(os.environ.get("LAAI_BELGELER", KOK / "belgeler"))
VERI = Path(os.environ.get("LAAI_VERI", KOK / "veri"))
VERITABANI = VERI / "laai.db"

# --- Modeller ---
SOHBET_MODELI = "qwen3.5:9b"
VEKTOR_MODELI = "bge-m3"

# LaAI kendi Ollama sunucusunu ayrı bir kapıda, 8 GB VRAM'e uygun ayarlarla açar.
OLLAMA_ADRES = "127.0.0.1:11435"
OLLAMA_URL = f"http://{OLLAMA_ADRES}"

# --- Arayüz ---
ARAYUZ_ADRES = "127.0.0.1"
ARAYUZ_KAPI = 8760

# --- Bağlam ---
# RTX 4060 8 GB ölçümü: 32768 -> 6,9 GB, 65536 -> 7,6 GB, 98304 -> 7,9 GB VRAM; hız üçünde de aynı.
BAGLAM = 65536           # modelin tek seferde gördüğü alan (token)
HIZLI_KARAKTER = 18000   # normal modda modele verilen belge metni
IKINCI_KARAKTER = 50000  # ilk bakışta bulunamayınca yapılan ikinci aramada verilen metin
DERIN_KARAKTER = 100000  # Derin modda modele verilen belge metni
EN_COK_DUSUNCE = 9000    # Derin modda düşünme sınırı (harf); aşılırsa doğrudan cevaba geçilir
EN_COK_GORSEL = 2       # cevapta modele doğrudan gösterilen sayfa görüntüsü

# --- Arama ---
# En iyi eşleşme bu benzerliğin altındaysa ve kelime de tutmuyorsa model hiç çağrılmaz.
EN_AZ_BENZERLIK = 0.45

# --- Dosya türleri ---
KOD = {
    ".ino", ".cpp", ".cc", ".c", ".h", ".hpp", ".cs", ".xaml", ".py", ".js", ".ts", ".java",
    ".m", ".rs", ".go", ".kt", ".html", ".css", ".xml", ".json", ".yaml", ".yml", ".ini",
    ".cfg", ".toml", ".sql", ".sh", ".bat", ".ps1", ".ui", ".qml",
}
METIN = {".txt", ".md", ".log", ".rst"}
TABLO = {".csv", ".tsv"}
GORSEL = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
OFIS = {".pdf", ".docx", ".pptx", ".xlsx", ".xlsm", ".ork"}
DESTEKLENEN = KOD | METIN | TABLO | GORSEL | OFIS

ATLANAN_KLASORLER = {
    "bin", "obj", ".git", ".vs", ".vscode", ".idea", ".pio", "node_modules", "__pycache__",
    "packages", "build", "debug", "release", "x64",
}
EN_BUYUK_DOSYA = 200 * 1024 * 1024

# Takımın belgelerinde aynı şey için kullanılan farklı adlar. Yeni eş adlar buraya eklenir.
ES_ADLAR = [
    ["ana paraşüt", "ikincil paraşüt", "ikinci ayrılma"],
    ["sürüklenme paraşütü", "birincil paraşüt", "birinci ayrılma"],
    ["tepe noktası", "apogee"],
]

# Birbirine karışmaması gereken sistemler. Soru birini sorarken alıntı yalnızca diğerinden söz ediyorsa cevap kabul edilmez.
# Takımın adlandırması değişirse buraya eklenir.
KARISMAYACAKLAR = [
    {"Özgün UKB": ["özgün ukb", "yedek ukb", "yedek uçuş"], "Ana UKB": ["ana ukb", "ticari ukb", "sky logic"],
     "görev yükü": ["görev yükü"]},
    {"ana paraşüt": ["ana paraşüt", "ikincil", "ikinci ayrılma"], "sürüklenme paraşütü": ["sürüklenme", "birincil", "birinci ayrılma"],
     "görev yükü paraşütü": ["görev yükü"]},
]
