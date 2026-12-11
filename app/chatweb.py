"""Chat web: una página para hablar con HomologaIA desde cualquier navegador, sin WhatsApp ni Telegram.
Usa exactamente la misma lógica que los otros canales (`atender`)."""
import re
import time
from collections import defaultdict, deque
from datetime import date
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from . import config
from .db import SessionLocal
from .ejemplos import EJEMPLOS, NOMBRES, generar
from .models import Telefono
from .reglas import ETIQUETA, clasificar, estado_documento

router = APIRouter(tags=["chat web"])
PAGINA = Path(__file__).parent / "static" / "chat.html"
_SESION = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_visitas: dict[str, deque] = defaultdict(deque)
LIMITE, VENTANA = 40, 600  # 40 acciones por sesión cada 10 minutos (protege la cuota gratuita de Groq)


def _validar(request: Request, sesion: str):
    if config.CHAT_CODIGO and request.headers.get("X-Chat-Codigo") != config.CHAT_CODIGO:
        raise HTTPException(401, "Código de acceso incorrecto")
    if not _SESION.match(sesion or ""):
        raise HTTPException(422, "Sesión inválida")
    q, ahora = _visitas[sesion], time.time()
    while q and ahora - q[0] > VENTANA:
        q.popleft()
    if len(q) >= LIMITE:
        raise HTTPException(429, "Demasiados mensajes seguidos; espera unos minutos")
    q.append(ahora)


def _atender(sesion: str, empresa: str, texto: str, media=None) -> list[str]:
    from .main import atender  # import tardío: main importa este módulo al final
    salida: list[str] = []
    atender(f"web:{sesion}", (empresa or "Empresa Demo").strip()[:60], texto, salida.append, (lambda: media) if media else None, auto=True)
    return salida


class Mensaje(BaseModel):
    sesion: str
    empresa: str = "Empresa Demo"
    texto: str


class Ejemplos(BaseModel):
    sesion: str
    empresa: str = "Empresa Demo"
    tipos: list[str]


@router.get("/chat", response_class=HTMLResponse, include_in_schema=False)
def pagina():
    return HTMLResponse(PAGINA.read_text(encoding="utf-8"))


@router.get("/chat/config")
def chat_config():
    return {"requiere_codigo": bool(config.CHAT_CODIGO), "ejemplos": {t: NOMBRES[t] for t in EJEMPLOS}}


@router.post("/chat/mensaje")
def chat_mensaje(body: Mensaje, request: Request):
    _validar(request, body.sesion)
    if not body.texto.strip():
        raise HTTPException(422, "Mensaje vacío")
    return {"mensajes": _atender(body.sesion, body.empresa, body.texto.strip()[:1000])}


@router.post("/chat/archivo")
async def chat_archivo(request: Request, sesion: str = Form(...), empresa: str = Form("Empresa Demo"), archivo: UploadFile = File(...)):
    _validar(request, sesion)
    return {"mensajes": _atender(sesion, empresa, "", (await archivo.read(), archivo.content_type or ""))}


@router.post("/chat/cargar-ejemplo")
def chat_cargar_ejemplo(body: Ejemplos, request: Request):
    _validar(request, body.sesion)
    salida: list[str] = []
    for t in body.tipos:
        if t not in EJEMPLOS:
            raise HTTPException(422, f"Tipo desconocido: {t}")
        salida += [f"📎 Enviaste un documento de ejemplo ({NOMBRES[t]})."] + _atender(body.sesion, body.empresa, "", (generar(t), "image/png"))
    return {"mensajes": salida}


@router.get("/chat/ejemplo/{tipo}.png")
def chat_ejemplo(tipo: str):
    if tipo not in EJEMPLOS:
        raise HTTPException(404, "No existe")
    return Response(generar(tipo), media_type="image/png")


@router.get("/chat/estado")
def chat_estado(request: Request, sesion: str):
    if config.CHAT_CODIGO and request.headers.get("X-Chat-Codigo") != config.CHAT_CODIGO:
        raise HTTPException(401, "Código de acceso incorrecto")
    if not _SESION.match(sesion):
        raise HTTPException(422, "Sesión inválida")
    db = SessionLocal()
    try:
        t = db.query(Telefono).filter_by(numero=f"web:{sesion}").first()
        if not t:
            return {"registrado": False}
        c, hoy = t.contratista, date.today()
        r = clasificar(c.documentos, hoy)
        docs = sorted((d for d in c.documentos), key=lambda d: d.fecha_vencimiento or date.max)
        return {
            "registrado": True, "empresa": c.nombre, "nivel": r["nivel"], "porcentaje": r["pct"],
            "riesgo": r["riesgo"], "reglas": r["reglas"],
            "documentos": [{"nombre": ETIQUETA.get(d.tipo, d.tipo), "vence": d.fecha_vencimiento.isoformat() if d.fecha_vencimiento else None,
                            "dias": (d.fecha_vencimiento - hoy).days if d.fecha_vencimiento else None,
                            "estado": estado_documento(d.fecha_vencimiento, hoy), "revision": d.ocr_estado == "requiere_revision"} for d in docs],
            "faltantes": [ETIQUETA[k] for k, e in r["estados"].items() if e["estado"] == "faltante"],
        }
    finally:
        db.close()
