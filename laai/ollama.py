"""Yerel Ollama sunucusuyla konuşan küçük istemci. Yalnızca 127.0.0.1'e bağlanır."""
from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import time
from collections.abc import Iterator

import httpx
import numpy as np

from . import config

_istemci = httpx.Client(base_url=config.OLLAMA_URL, timeout=httpx.Timeout(600, connect=5), trust_env=False)


class OllamaHatasi(RuntimeError):
    pass


def ayakta() -> bool:
    try:
        return _istemci.get("/api/version", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def baslat() -> subprocess.Popen | None:
    """Sunucu kapalıysa açar. Zaten açıksa None döner."""
    if ayakta():
        return None
    exe = shutil.which("ollama")
    if not exe:
        raise OllamaHatasi("Ollama bulunamadı. ollama.com adresinden kurulmalı.")
    ortam = os.environ | {
        "OLLAMA_HOST": config.OLLAMA_ADRES,
        "OLLAMA_FLASH_ATTENTION": "1",
        "OLLAMA_KV_CACHE_TYPE": "q8_0",      # bağlam belleğini yarıya indirir
        "OLLAMA_MAX_LOADED_MODELS": "2",     # sohbet (GPU) + vektör (işlemci)
        "OLLAMA_NUM_PARALLEL": "1",
        "OLLAMA_KEEP_ALIVE": "2h",
        "OLLAMA_NO_CLOUD": "1",
    }
    config.VERI.mkdir(exist_ok=True)
    kayit = open(config.VERI / "ollama.log", "w", encoding="utf-8")
    surec = subprocess.Popen([exe, "serve"], env=ortam, stdout=kayit, stderr=subprocess.STDOUT)
    for _ in range(60):
        if ayakta():
            return surec
        if surec.poll() is not None:
            break
        time.sleep(0.5)
    surec.terminate()
    raise OllamaHatasi("Ollama başlatılamadı. Ayrıntı: veri/ollama.log")


def eksik_modeller() -> list[str]:
    var = {m["name"] for m in _istemci.get("/api/tags").json()["models"]}
    return [m for m in (config.SOHBET_MODELI, config.VEKTOR_MODELI) if m not in var and f"{m}:latest" not in var]


def islemcide_mi() -> bool:
    """Sohbet modeli yüklü ama ekran kartını hiç kullanmıyorsa True (cevaplar çok yavaşlar)."""
    try:
        modeller = _istemci.get("/api/ps", timeout=2).json().get("models") or []
    except (httpx.HTTPError, ValueError):
        return False
    return any(m["name"] == config.SOHBET_MODELI and not m.get("size_vram") for m in modeller)


def _denetle(r: httpx.Response) -> None:
    if r.status_code != 200:
        r.read()
        try:
            ileti = r.json().get("error", r.text)
        except ValueError:
            ileti = r.text
        raise OllamaHatasi(ileti)


def gom(metinler: list[str]) -> np.ndarray:
    """Metinleri vektöre çevirir. İşlemcide çalışır, VRAM sohbet modeline kalır."""
    cikti = []
    for i in range(0, len(metinler), 16):
        r = _istemci.post("/api/embed", json={
            "model": config.VEKTOR_MODELI, "input": metinler[i:i + 16], "truncate": True, "keep_alive": "2h",
            "options": {"num_gpu": 0, "num_ctx": 4096}})
        _denetle(r)
        cikti += r.json()["embeddings"]
    return np.asarray(cikti, np.float32)


_tam_gpu = True


def sohbet(mesajlar: list[dict], dusun: bool = False, en_cok: int = 1200, sicaklik: float = 0) -> Iterator[tuple[str, str | dict]]:
    """('dusunce', metin), ('metin', metin) ve sonunda ('bitti', ölçümler) üretir."""
    global _tam_gpu
    basladi = False
    try:
        for olay in _sohbet(mesajlar, dusun, en_cok, sicaklik):
            basladi = True
            yield olay
    except OllamaHatasi:
        # VRAM başka bir programca doldurulmuş olabilir: yerleşimi Ollama'ya bırakıp bir kez daha dene.
        if basladi or not _tam_gpu:
            raise
        _tam_gpu = False
        yield from _sohbet(mesajlar, dusun, en_cok, sicaklik)


def _sohbet(mesajlar: list[dict], dusun: bool, en_cok: int, sicaklik: float) -> Iterator[tuple[str, str | dict]]:
    for m in mesajlar:
        if "images" in m:
            m["images"] = [base64.b64encode(g).decode() if isinstance(g, bytes) else g for g in m["images"]]
    govde = {
        "model": config.SOHBET_MODELI, "messages": mesajlar, "stream": True, "think": dusun, "keep_alive": "2h",
        "options": {"num_ctx": config.BAGLAM, "temperature": sicaklik, "num_predict": en_cok,
                    # Modelin varsayılanı 1.5; tekrar eden sayı ve kod adlarını bozmasın diye kapalı.
                    "presence_penalty": 0},
    }
    if _tam_gpu:
        # Ollama kendi başına 1 GB'tan fazla pay bırakıp birkaç katmanı işlemciye atıyor; bu hızı %40 düşürüyor.
        govde["options"]["num_gpu"] = 99
    with _istemci.stream("POST", "/api/chat", json=govde) as r:
        _denetle(r)
        for satir in r.iter_lines():
            if not satir:
                continue
            j = json.loads(satir)
            if "error" in j:
                raise OllamaHatasi(j["error"])
            m = j.get("message", {})
            if m.get("thinking"):
                yield "dusunce", m["thinking"]
            if m.get("content"):
                yield "metin", m["content"]
            if j.get("done"):
                yield "bitti", {k: j.get(k) for k in (
                    "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration", "load_duration", "done_reason")}
