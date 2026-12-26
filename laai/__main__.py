"""LaAI'yi başlatır: Ollama sunucusu, model, arayüz ve tarayıcı."""
import logging
import socket
import sys
import threading
import webbrowser

import uvicorn

from . import config, ollama
from .server import uygulama


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    adres = f"http://{config.ARAYUZ_ADRES}:{config.ARAYUZ_KAPI}"
    tarayici = "--tarayicisiz" not in sys.argv
    with socket.socket() as s:
        if s.connect_ex((config.ARAYUZ_ADRES, config.ARAYUZ_KAPI)) == 0:
            print(f"LaAI zaten açık: {adres}")
            if tarayici:
                webbrowser.open(adres)
            return 0
    print("LaAI başlatılıyor...")
    surec = None
    try:
        surec = ollama.baslat()
        eksik = ollama.eksik_modeller()
        if eksik:
            print("Eksik model: " + ", ".join(eksik))
            print("İnternete bağlıyken bir kez şunu çalıştır: ollama pull " + eksik[0])
            return 1

        def isit():
            try:  # ilk soru beklemesin diye modelleri belleğe al
                ollama.gom(["merhaba"])
                list(ollama.sohbet([{"role": "user", "content": "merhaba"}], en_cok=1))
                print("Model hazır.")
                if ollama.islemcide_mi():
                    print("UYARI: Model ekran kartını kullanmıyor, cevaplar çok yavaş olur. Ollama'yı yeniden kur: "
                          "winget install --id Ollama.Ollama --force")
            except Exception as e:
                print(f"Model belleğe alınamadı: {e}")

        threading.Thread(target=isit, daemon=True).start()
        if tarayici:
            threading.Timer(1.5, webbrowser.open, [adres]).start()
        print(f"Arayüz: {adres}\nKapatmak için bu pencereyi kapat ya da Ctrl+C'ye bas.")
        uvicorn.run(uygulama(), host=config.ARAYUZ_ADRES, port=config.ARAYUZ_KAPI, log_level="warning")
        return 0
    except ollama.OllamaHatasi as e:
        print(f"HATA: {e}")
        return 1
    finally:
        if surec:
            surec.terminate()


if __name__ == "__main__":
    sys.exit(main())
