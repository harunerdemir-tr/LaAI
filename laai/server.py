"""Yalnızca bu bilgisayardan erişilen arayüz sunucusu."""
from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import config, ollama, qa, readers
from .indexer import Dizinleyici
from .store import Depo

log = logging.getLogger("laai")
WEB = Path(__file__).parent / "web"


class Gecmis(BaseModel):
    soru: str = Field(max_length=4000)
    cevap: str = Field(max_length=20000)


class Soru(BaseModel):
    soru: str = Field(min_length=1, max_length=4000)
    gecmis: list[Gecmis] = []
    derin: bool = False
    gorsel: str | None = Field(default=None, max_length=28_000_000)


def guvenli_yol(goreli: str) -> Path:
    """belgeler/ dışına çıkan yolları reddeder."""
    kok = config.BELGELER.resolve()
    p = (kok / goreli).resolve()
    if p == kok or not p.is_relative_to(kok):
        raise HTTPException(400, "Geçersiz dosya yolu")
    return p


def temiz_ad(ad: str) -> str:
    parcalar = [re.sub(r'[<>:"|?*\x00-\x1f]', "_", p).strip(" .") for p in re.split(r"[\\/]+", ad)]
    return "/".join(p for p in parcalar if p)


def _kenara_al(p: Path) -> None:
    """Kullanıcının dosyası yok edilmez, veri/silinenler altına taşınır."""
    hedef = config.VERI / "silinenler"
    hedef.mkdir(parents=True, exist_ok=True)
    shutil.move(str(p), str(hedef / f"{time.strftime('%Y%m%d-%H%M%S')}_{time.time_ns() % 10**6}_{p.name}"))


def uygulama() -> FastAPI:
    config.VERI.mkdir(exist_ok=True)
    config.BELGELER.mkdir(exist_ok=True)
    depo = Depo(config.VERITABANI)
    dizin = Dizinleyici(depo)

    @asynccontextmanager
    async def omur(_):
        dizin.baslat()
        yield
        dizin.durdur()

    app = FastAPI(lifespan=omur, docs_url=None, redoc_url=None, openapi_url=None)
    izinli = {f"{h}:{config.ARAYUZ_KAPI}" for h in ("127.0.0.1", "localhost")}

    @app.middleware("http")
    async def yalnizca_yerel(istek: Request, sonraki):
        # Başka bir web sitesinin tarayıcı üzerinden bu sunucuya erişmesini engeller.
        kaynak = istek.headers.get("origin")
        if istek.headers.get("host") not in izinli or (kaynak and kaynak.removeprefix("http://") not in izinli):
            return JSONResponse({"detail": "İzin yok"}, 403)
        return await sonraki(istek)

    @app.get("/")
    def ana():
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/durum")
    def durum():
        return {"dosyalar": [{k: d[k] for k in ("yol", "durum", "uyari", "parca_sayisi", "kalan_is")}
                             for d in depo.dosyalar()],
                "su_an": dizin.su_an, "model": config.SOHBET_MODELI, "yavas": ollama.islemcide_mi()}

    @app.post("/api/yukle")
    def yukle(dosyalar: list[UploadFile] = File(...), klasor: str = Form("")):
        yuklenen, atlanan = [], []
        for d in dosyalar:
            ad = temiz_ad(f"{klasor}/{d.filename or ''}")
            parcalar = ad.lower().split("/")
            if any(p in config.ATLANAN_KLASORLER for p in parcalar[:-1]):
                continue  # bin/obj gibi derleme çıktıları
            if Path(ad).suffix.lower() not in config.DESTEKLENEN:
                atlanan.append(ad)
                continue
            hedef = guvenli_yol(ad)
            hedef.parent.mkdir(parents=True, exist_ok=True)
            gecici = hedef.with_name(f".{hedef.name}.yukleniyor")
            with open(gecici, "wb") as f:
                shutil.copyfileobj(d.file, f)
            if hedef.exists():
                _kenara_al(hedef)
            gecici.replace(hedef)
            yuklenen.append(ad)
        dizin.uyandir()
        return {"yuklenen": yuklenen, "atlanan": atlanan}

    @app.delete("/api/dosya")
    def sil(yol: str):
        p = guvenli_yol(yol)
        if p.is_file():
            _kenara_al(p)
        depo.dosya_sil(yol)
        return {"tamam": True}

    @app.get("/api/goster")
    def goster(yol: str, yer: str, bas: int, son: int):
        p = guvenli_yol(yol)
        if yer == "satir" and p.is_file():
            satirlar = readers.metin_ac(p).splitlines()
            ilk = max(1, bas - 12)
            return {"satirlar": [[n, satirlar[n - 1][:600]] for n in range(ilk, min(len(satirlar), son + 12) + 1)]}
        return {"metin": "\n\n".join(b.metin for b in depo.yerdekiler(yol, yer, bas, son))}

    @app.get("/api/goruntu")
    def goruntu(yol: str, no: int):
        try:
            return Response(readers.gorsel_al(guvenli_yol(yol), no, 1800), media_type="image/jpeg")
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(404, "Görüntü açılamadı")

    @app.post("/api/sor")
    def sor(s: Soru):
        gorsel = None
        if s.gorsel:
            try:
                gorsel = readers.kucult(base64.b64decode(s.gorsel.split(",")[-1], validate=True))
            except (binascii.Error, OSError):
                raise HTTPException(400, "Görsel okunamadı")

        def akis():
            with dizin:  # arka plan işi soruya yer açar
                try:
                    for olay in qa.cevapla(depo, s.soru, [g.model_dump() for g in s.gecmis], s.derin, gorsel):
                        yield json.dumps(olay, ensure_ascii=False) + "\n"
                except Exception as e:
                    log.exception("Soru cevaplanamadı")
                    yield json.dumps({"tur": "hata", "metin": f"Cevap üretilemedi: {e}"}, ensure_ascii=False) + "\n"
            dizin.uyandir()

        return StreamingResponse(akis(), media_type="application/x-ndjson")

    return app
