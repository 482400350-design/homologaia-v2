import os
import secrets
import uuid
from datetime import date, datetime
from typing import Literal
from urllib.parse import urlparse

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Query, Request, Security, UploadFile
from fastapi.responses import Response
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import config
from .avisos import generar_avisos, get_plazos, set_plazos
from .db import Base, engine, get_db
from .extraccion import extraer_campos
from . import agente, kapso, telegram, whatsapp
from .db import SessionLocal
from .models import Aviso, Contratista, Documento, Telefono
from .reglas import ETIQUETA
from .ocr import texto_de_archivo
from .reglas import clasificar, estado_documento

app = FastAPI(
    title="HomologaIA API", version="0.2.0",
    description="Backend de HomologaIA: documentos de contratistas mineros, homologación y avisos por WhatsApp. "
                "Los criterios de homologación son un EJEMPLO PROVISIONAL, no requisitos oficiales de Peñoles.",
)
Base.metadata.create_all(engine)


@app.on_event("startup")
def _arranque():
    telegram.registrar_webhook()  # no hace nada si falta TELEGRAM_BOT_TOKEN o PUBLIC_URL
os.makedirs(config.UPLOAD_DIR, exist_ok=True)

_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def auth(key: str | None = Security(_key_header)):
    if not key or not secrets.compare_digest(key, config.API_KEY):
        raise HTTPException(401, "API key inválida")


MIMES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}

# ---------- esquemas ----------
class DocumentoOut(BaseModel):
    id: str
    contratista_id: str
    tipo: str
    fecha_emision: date | None
    fecha_vencimiento: date | None
    emisor: str | None
    estado: Literal["vigente", "por_vencer", "vencido", "pendiente_revision"]
    ocr_estado: Literal["en_proceso", "completado", "requiere_revision", "error"]
    confianza_extraccion: float
    dias_para_vencer: int | None = None


class DocumentoPatch(BaseModel):
    tipo: str | None = None
    fecha_emision: date | None = None
    fecha_vencimiento: date | None = None
    emisor: str | None = None


class DesdeUrl(BaseModel):
    media_url: str
    telefono: str
    mime_type: str | None = None
    tipo_sugerido: str | None = None


class ContratistaIn(BaseModel):
    nombre: str
    rfc: str | None = None
    telefonos: list[str] = Field(min_length=1)


class ContratistaOut(BaseModel):
    id: str
    nombre: str
    rfc: str | None
    telefonos: list[str]


class AvisoOut(BaseModel):
    id: str
    contratista_id: str
    telefono_whatsapp: str
    documento_id: str
    tipo: Literal["por_vencer", "vencido"]
    dias_para_vencer: int
    mensaje: str
    programado_para: datetime
    enviado: bool


class PlazosAviso(BaseModel):
    dias_antes: list[int] = Field(json_schema_extra={"example": [60, 30, 15, 7]})
    avisar_al_vencer: bool = True


# ---------- utilidades ----------
def norm_tel(t: str) -> str:
    d = "".join(c for c in t if c.isdigit())
    if len(d) < 10:
        raise HTTPException(422, "Teléfono inválido")
    return d[-10:]  # MX: WhatsApp a veces antepone 521; comparamos los últimos 10 dígitos


def contratista_por_tel(db: Session, tel: str) -> Contratista:
    t = db.query(Telefono).filter_by(numero=norm_tel(tel)).first()
    if not t:
        raise HTTPException(404, "Teléfono no registrado: el contratista no está dado de alta")
    return t.contratista


def doc_out(d: Documento) -> DocumentoOut:
    dias = (d.fecha_vencimiento - date.today()).days if d.fecha_vencimiento else None
    return DocumentoOut(id=d.id, contratista_id=d.contratista_id, tipo=d.tipo, fecha_emision=d.fecha_emision,
                        fecha_vencimiento=d.fecha_vencimiento, emisor=d.emisor,
                        estado=estado_documento(d.fecha_vencimiento), ocr_estado=d.ocr_estado,
                        confianza_extraccion=d.confianza_extraccion, dias_para_vencer=dias)


def procesar(db: Session, c: Contratista, contenido: bytes, mime: str, tipo_sugerido: str | None) -> Documento:
    if len(contenido) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, "Archivo demasiado grande")
    if mime not in MIMES and contenido[:4] != b"%PDF":
        raise HTTPException(415, "Formato no soportado (use JPG, PNG, WEBP o PDF)")
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}.get(mime, ".pdf")
    ruta = os.path.join(config.UPLOAD_DIR, f"{uuid.uuid4()}{ext}")
    with open(ruta, "wb") as f:
        f.write(contenido)
    texto = texto_de_archivo(contenido, mime, config.OCR_LANG)
    campos = extraer_campos(texto) if texto.strip() else None
    d = Documento(contratista_id=c.id, archivo=ruta, texto_ocr=texto or None)
    if campos:
        d.tipo = campos["tipo"] if campos["tipo"] != "otro" else (tipo_sugerido or "otro")
        d.fecha_emision, d.fecha_vencimiento, d.emisor = campos["fecha_emision"], campos["fecha_vencimiento"], campos["emisor"]
        d.confianza_extraccion = campos["confianza"]
        d.ocr_estado = "completado" if campos["completo"] and campos["confianza"] >= 0.6 else "requiere_revision"
    else:
        d.tipo = tipo_sugerido or "otro"
        d.ocr_estado = "requiere_revision"
    db.add(d)
    db.commit()
    return d


def descargar_medio(url: str) -> tuple[bytes, str]:
    """Descarga el archivo que mandó el usuario. Las credenciales de Twilio solo se envían a hosts de Twilio."""
    host = urlparse(url).hostname or ""
    auth = (config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN) if (config.TWILIO_ACCOUNT_SID and host.endswith("twilio.com")) else None
    try:
        r = httpx.get(url, auth=auth, timeout=30, follow_redirects=True)
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise HTTPException(502, f"No se pudo descargar el archivo: {e}")
    return r.content, r.headers.get("content-type", "")


def _fmt(d):
    return d.strftime("%d/%m/%Y") if d else "no detectada"


def texto_documento_recibido(d: Documento) -> str:
    et = ETIQUETA.get(d.tipo, "documento")
    if d.ocr_estado == "completado":
        return (f"Recibí su {et}. Vencimiento detectado: {_fmt(d.fecha_vencimiento)} ({estado_documento(d.fecha_vencimiento).replace('_', ' ')}). "
                "Si algún dato está mal, dígame el correcto (por ejemplo: \"vence el 15/03/2027\").")
    return (f"Recibí su archivo como {et}, pero no pude leer todos los datos (vencimiento: {_fmt(d.fecha_vencimiento)}). "
            "Dígame la fecha de vencimiento correcta o envíe una foto más clara.")


def atender(ident: str, nombre: str, texto: str, enviar, obtener_media, auto: bool | None = None):
    """Lógica común a WhatsApp y Telegram. Se ejecuta en segundo plano para responder rápido al proveedor.
    ident: identificador guardado en la base (últimos 10 dígitos o 'tg:<chat_id>').
    enviar(texto): manda la respuesta. obtener_media(): devuelve (bytes, mime) o None."""
    db = SessionLocal()
    try:
        t = db.query(Telefono).filter_by(numero=ident).first()
        if not t:
            if not (config.AUTO_REGISTRO if auto is None else auto):
                enviar("Su cuenta aún no está registrada en HomologaIA. Pida a su administrador que la dé de alta.")
                return
            c = Contratista(nombre=nombre or f"Contratista {ident[-4:]}", telefonos=[Telefono(numero=ident)])
            db.add(c)
            db.commit()
            enviar("¡Hola! Soy HomologaIA. Lo registré; envíe aquí fotos o PDF de sus documentos (póliza, STPS, IMSS, SAT, permiso ambiental) y le aviso antes de que venzan.")
        else:
            c = t.contratista
        media = obtener_media() if obtener_media else None
        if not media and (texto or "").strip().lower() in ("cargar ejemplos", "cargar ejemplo", "ejemplos"):
            from .ejemplos import EJEMPLOS, generar
            for tipo in EJEMPLOS:
                procesar(db, c, generar(tipo), "image/png", None)
            enviar("Listo: cargué los 5 documentos de ejemplo (ficticios). Pregúnteme, por ejemplo: ¿en qué nivel estoy y por qué?")
            return
        if media:
            try:
                d = procesar(db, c, media[0], (media[1] or "").split(";")[0], None)
                resp = texto_documento_recibido(d)
            except HTTPException as e:
                resp = f"No pude procesar el archivo: {e.detail}"
        else:
            resp = agente.responder(db, c, texto or "Hola")
        enviar(resp)
    except Exception:
        import logging
        logging.getLogger("homologaia").exception("Error atendiendo mensaje")
        enviar("Tuve un problema técnico. Intente de nuevo en unos minutos.")
    finally:
        db.close()


def atender_whatsapp(telefono: str, nombre_perfil: str, texto: str, media_url: str | None, media_tipo: str | None):
    def media():
        if not media_url:
            return None
        contenido, mime_r = descargar_medio(media_url)
        return contenido, media_tipo or mime_r
    atender(norm_tel(telefono), nombre_perfil, texto, lambda t: whatsapp.enviar(telefono, t), media)


def atender_kapso(telefono: str, nombre: str, texto: str):
    atender(norm_tel(telefono), nombre, texto, lambda t: kapso.enviar(telefono, t), None)


def atender_telegram(chat_id: int, nombre: str, texto: str, file_id: str | None, mime: str | None):
    def media():
        if not file_id:
            return None
        try:
            return telegram.descargar(file_id), mime or "image/jpeg"
        except Exception:
            raise HTTPException(502, "no se pudo descargar el archivo de Telegram")
    atender(f"tg:{chat_id}", nombre, texto, lambda t: telegram.enviar(chat_id, t), media)


# ---------- endpoints ----------
@app.get("/health", tags=["sistema"])
def health():
    return {"ok": True}


@app.post("/contratistas", response_model=ContratistaOut, status_code=201, tags=["contratistas"], dependencies=[Depends(auth)])
def crear_contratista(body: ContratistaIn, db: Session = Depends(get_db)):
    nums = [norm_tel(t) for t in body.telefonos]
    for n in nums:
        if db.query(Telefono).filter_by(numero=n).first():
            raise HTTPException(409, f"El teléfono {n} ya está registrado")
    c = Contratista(nombre=body.nombre, rfc=body.rfc, telefonos=[Telefono(numero=n) for n in nums])
    db.add(c)
    db.commit()
    return ContratistaOut(id=c.id, nombre=c.nombre, rfc=c.rfc, telefonos=nums)


@app.get("/contratistas", response_model=ContratistaOut, tags=["contratistas"], dependencies=[Depends(auth)],
         summary="Buscar contratista por teléfono de WhatsApp")
def buscar_contratista(telefono: str = Query(..., examples=["+524921234567"]), db: Session = Depends(get_db)):
    c = contratista_por_tel(db, telefono)
    return ContratistaOut(id=c.id, nombre=c.nombre, rfc=c.rfc, telefonos=[t.numero for t in c.telefonos])


@app.post("/documentos", response_model=DocumentoOut, status_code=202, tags=["documentos"], dependencies=[Depends(auth)],
          summary="Subir un documento (archivo binario)")
async def subir_documento(archivo: UploadFile = File(...), telefono: str = Form(...), tipo_sugerido: str | None = Form(None),
                          db: Session = Depends(get_db)):
    c = contratista_por_tel(db, telefono)
    return doc_out(procesar(db, c, await archivo.read(), archivo.content_type or "", tipo_sugerido))


@app.post("/documentos/desde-url", response_model=DocumentoOut, status_code=202, tags=["documentos"], dependencies=[Depends(auth)],
          summary="Descargar el medio de WhatsApp (URL del archivo de WhatsApp) y procesarlo")
def subir_desde_url(body: DesdeUrl, db: Session = Depends(get_db)):
    c = contratista_por_tel(db, body.telefono)
    if urlparse(body.media_url).scheme != "https":
        raise HTTPException(422, "media_url debe ser https")
    contenido, mime_r = descargar_medio(body.media_url)
    mime = (body.mime_type or mime_r).split(";")[0].strip()
    return doc_out(procesar(db, c, contenido, mime, body.tipo_sugerido))


@app.get("/documentos", response_model=list[DocumentoOut], tags=["documentos"], dependencies=[Depends(auth)])
def listar_documentos(contratista_id: str, estado: Literal["vigente", "por_vencer", "vencido", "pendiente_revision"] | None = None,
                      db: Session = Depends(get_db)):
    out = [doc_out(d) for d in db.query(Documento).filter_by(contratista_id=contratista_id).order_by(Documento.fecha_vencimiento)]
    return [d for d in out if not estado or d.estado == estado]


@app.get("/documentos/{id}", response_model=DocumentoOut, tags=["documentos"], dependencies=[Depends(auth)])
def obtener_documento(id: str, db: Session = Depends(get_db)):
    d = db.get(Documento, id)
    if not d:
        raise HTTPException(404, "No existe")
    return doc_out(d)


@app.patch("/documentos/{id}", response_model=DocumentoOut, tags=["documentos"], dependencies=[Depends(auth)],
           summary="Corregir datos extraídos (revisión manual)")
def corregir_documento(id: str, body: DocumentoPatch, db: Session = Depends(get_db)):
    d = db.get(Documento, id)
    if not d:
        raise HTTPException(404, "No existe")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(d, k, v)
    d.ocr_estado = "completado"
    d.confianza_extraccion = 1.0
    db.commit()
    return doc_out(d)


@app.get("/contratistas/{id}/homologacion", tags=["homologacion"], dependencies=[Depends(auth)],
         summary="Nivel de homologación, reglas aplicadas y riesgo")
def homologacion(id: str, db: Session = Depends(get_db)):
    c = db.get(Contratista, id)
    if not c:
        raise HTTPException(404, "No existe")
    r = clasificar(c.documentos)
    return {
        "contratista_id": c.id, "nivel": r["nivel"], "criterios_provisionales": True,
        "porcentaje_documentos_vigentes": r["pct"], "reglas_aplicadas": r["reglas"], "riesgo": r["riesgo"],
        "documentos_requeridos": {t: {"estado": e["estado"], "dias_para_vencer": e["dias"],
                                      "fecha_vencimiento": e["documento"].fecha_vencimiento if e["documento"] else None}
                                  for t, e in r["estados"].items()},
    }


@app.get("/avisos", response_model=list[AvisoOut], tags=["avisos"], dependencies=[Depends(auth)],
         summary="Avisos pendientes de enviar (genera los del día antes de listar)")
def listar_avisos(enviado: bool = False, hasta: datetime | None = None, db: Session = Depends(get_db)):
    generar_avisos(db)
    q = db.query(Aviso).filter_by(enviado=enviado)
    if hasta:
        q = q.filter(Aviso.programado_para <= hasta)
    return q.order_by(Aviso.programado_para).all()


@app.post("/avisos/{id}/enviado", tags=["avisos"], dependencies=[Depends(auth)])
def marcar_enviado(id: str, db: Session = Depends(get_db)):
    a = db.get(Aviso, id)
    if not a:
        raise HTTPException(404, "No existe")
    a.enviado = True
    db.commit()
    return {"ok": True}


@app.get("/config/plazos-aviso", response_model=PlazosAviso, tags=["avisos"], dependencies=[Depends(auth)])
def ver_plazos(db: Session = Depends(get_db)):
    return get_plazos(db)


@app.put("/config/plazos-aviso", response_model=PlazosAviso, tags=["avisos"], dependencies=[Depends(auth)])
def guardar_plazos(body: PlazosAviso, db: Session = Depends(get_db)):
    return set_plazos(db, body.dias_antes, body.avisar_al_vencer)


@app.post("/whatsapp/twilio", tags=["whatsapp"], summary="Webhook de Twilio (mensajes entrantes de WhatsApp)")
async def webhook_twilio(request: Request, background: BackgroundTasks):
    f = dict((await request.form()).items())
    url = (config.PUBLIC_URL + "/whatsapp/twilio") if config.PUBLIC_URL else str(request.url)
    if not whatsapp.firma_valida(url, f, request.headers.get("X-Twilio-Signature")):
        raise HTTPException(403, "Firma inválida")
    background.add_task(atender_whatsapp, f.get("From", "").replace("whatsapp:", ""), f.get("ProfileName", ""),
                        f.get("Body", ""), f.get("MediaUrl0") if int(f.get("NumMedia", "0") or 0) > 0 else None,
                        f.get("MediaContentType0"))
    return Response(content="<Response/>", media_type="application/xml")


@app.post("/avisos/enviar-pendientes", tags=["avisos"], dependencies=[Depends(auth)],
          summary="Genera y envía por WhatsApp los avisos de hoy (llamar 1 vez al día)")
def enviar_pendientes(db: Session = Depends(get_db)):
    generar_avisos(db)
    enviados = fallidos = 0
    for a in db.query(Aviso).filter_by(enviado=False).all():
        ok = (telegram.enviar(a.telefono_whatsapp[3:], a.mensaje) if a.telefono_whatsapp.startswith("tg:")
              else kapso.enviar(a.telefono_whatsapp, a.mensaje) if config.KAPSO_API_KEY
              else whatsapp.enviar(a.telefono_whatsapp, a.mensaje))
        if ok:
            a.enviado = True
            enviados += 1
        else:
            fallidos += 1  # p. ej. fuera de la ventana de 24 h sin plantilla aprobada: se reintenta mañana
    db.commit()
    return {"enviados": enviados, "fallidos": fallidos}


@app.post("/whatsapp/kapso", tags=["whatsapp"], summary="Webhook de Kapso (mensajes entrantes de WhatsApp)")
async def webhook_kapso(request: Request, background: BackgroundTasks, token: str = Query("")):
    if not config.KAPSO_API_KEY:
        raise HTTPException(503, "Kapso no configurado")
    if config.KAPSO_WEBHOOK_TOKEN and token != config.KAPSO_WEBHOOK_TOKEN:
        raise HTTPException(403, "Token inválido")
    cuerpo = await request.json()
    items = cuerpo["data"] if isinstance(cuerpo, dict) and cuerpo.get("batch") else [cuerpo]
    for it in items:
        msg = (it or {}).get("message") or {}
        conv = (it or {}).get("conversation") or {}
        tel = msg.get("from") or conv.get("phone_number")
        if not tel or msg.get("kapso", {}).get("direction") == "outbound":
            continue
        if msg.get("type") == "text":
            texto = ((msg.get("text") or {}).get("body") or "").strip()
        else:
            texto = "El documento por foto no está disponible en este canal todavía; escriba su pregunta o envíe: cargar ejemplos"
        nombre = (conv.get("contact_name") or (conv.get("contact") or {}).get("name") or "")
        background.add_task(atender_kapso, tel, nombre, texto)
    return {"ok": True}


@app.post("/telegram/webhook", tags=["telegram"], summary="Webhook de Telegram (mensajes entrantes)")
async def webhook_telegram(request: Request, background: BackgroundTasks):
    if not config.TELEGRAM_BOT_TOKEN:
        raise HTTPException(503, "Telegram no configurado")
    if request.headers.get("X-Telegram-Bot-Api-Secret-Token") != telegram.secreto():
        raise HTTPException(403, "Secreto inválido")
    msg = (await request.json()).get("message")
    if not msg:
        return {"ok": True}
    file_id = mime = None
    if msg.get("photo"):
        file_id, mime = msg["photo"][-1]["file_id"], "image/jpeg"
    elif msg.get("document"):
        file_id, mime = msg["document"]["file_id"], msg["document"].get("mime_type")
    texto = (msg.get("text") or msg.get("caption") or "").strip()
    if texto.startswith("/start"):
        texto = "Hola"
    background.add_task(atender_telegram, msg["chat"]["id"], (msg.get("from") or {}).get("first_name", ""), texto, file_id, mime)
    return {"ok": True}


from .chatweb import router as _chat_router  # noqa: E402  (al final: usa funciones definidas arriba)
app.include_router(_chat_router)
