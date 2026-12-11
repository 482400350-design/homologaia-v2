"""Agente conversacional: un modelo Llama que SOLO puede hablar con los datos que le devuelven estas herramientas.
El contratista se fija por el teléfono de quien escribe, nunca lo elige el modelo (no se mezclan datos entre empresas)."""
import json
import logging
from datetime import date

import httpx
from sqlalchemy.orm import Session

from . import config
from .models import Contratista, Documento, Mensaje
from .reglas import ETIQUETA, clasificar, estado_documento

log = logging.getLogger("homologaia.agente")

SISTEMA = """Eres HomologaIA, asistente de WhatsApp que ayuda a contratistas mineros de Zacatecas a mantener al día sus documentos de homologación.
Reglas:
- Solo afirmas datos que te devuelvan las herramientas. Si no tienes el dato, dilo; nunca inventes fechas, niveles ni requisitos.
- Los criterios de nivel (En desarrollo, Productivo, Visionario, Competitivo) son un EJEMPLO PROVISIONAL, no requisitos oficiales de Peñoles. Si preguntan por requisitos oficiales, dilo y sugiere confirmarlos con la minera.
- Cuando des un nivel o un riesgo, explica brevemente las reglas o motivos que devuelve la herramienta.
- Para registrar un documento, pide que envíen una foto o PDF por este chat. Si el usuario dice que un dato extraído es incorrecto, usa corregir_ultimo_documento con lo que él indique.
- No das asesoría legal. Respuestas cortas, en español de México, tono amable, sin tecnicismos.
Hoy es {hoy}. Empresa con la que hablas: {empresa}."""

TOOLS = [
    {"type": "function", "function": {"name": "consultar_documentos", "description": "Lista los documentos de la empresa con tipo, vencimiento, días restantes y estado.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "consultar_homologacion", "description": "Nivel de homologación actual, reglas aplicadas, riesgo y estado de cada documento requerido.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "corregir_ultimo_documento", "description": "Corrige el último documento subido cuando el usuario indica que un dato está mal.",
     "parameters": {"type": "object", "properties": {
         "tipo": {"type": "string", "enum": ["poliza_seguro", "constancia_stps", "opinion_imss", "opinion_sat", "permiso_ambiental", "otro"]},
         "fecha_vencimiento": {"type": "string", "description": "AAAA-MM-DD"},
         "fecha_emision": {"type": "string", "description": "AAAA-MM-DD"}}}}},
]


def _doc(d: Documento) -> dict:
    return {"id": d.id, "documento": ETIQUETA.get(d.tipo, d.tipo), "tipo": d.tipo,
            "fecha_emision": d.fecha_emision.isoformat() if d.fecha_emision else None,
            "fecha_vencimiento": d.fecha_vencimiento.isoformat() if d.fecha_vencimiento else None,
            "dias_para_vencer": (d.fecha_vencimiento - date.today()).days if d.fecha_vencimiento else None,
            "estado": estado_documento(d.fecha_vencimiento), "requiere_revision": d.ocr_estado == "requiere_revision"}


def ejecutar_herramienta(db: Session, c: Contratista, nombre: str, args: dict) -> dict:
    if nombre == "consultar_documentos":
        docs = sorted(c.documentos, key=lambda d: d.fecha_vencimiento or date.max)
        return {"documentos": [_doc(d) for d in docs]} if docs else {"documentos": [], "nota": "Aún no ha enviado documentos"}
    if nombre == "consultar_homologacion":
        r = clasificar(c.documentos)
        return {"nivel": r["nivel"], "criterios_provisionales": True, "porcentaje_documentos_con_vigencia": r["pct"],
                "reglas": r["reglas"], "riesgo": r["riesgo"],
                "documentos_requeridos": {ETIQUETA[t]: {"estado": e["estado"], "dias_para_vencer": e["dias"]} for t, e in r["estados"].items()}}
    if nombre == "corregir_ultimo_documento":
        d = db.query(Documento).filter_by(contratista_id=c.id).order_by(Documento.creado.desc()).first()
        if not d:
            return {"error": "No hay documentos para corregir"}
        try:
            if args.get("tipo"):
                d.tipo = args["tipo"]
            if args.get("fecha_vencimiento"):
                d.fecha_vencimiento = date.fromisoformat(args["fecha_vencimiento"])
            if args.get("fecha_emision"):
                d.fecha_emision = date.fromisoformat(args["fecha_emision"])
        except ValueError:
            return {"error": "Fecha inválida, use AAAA-MM-DD"}
        d.ocr_estado, d.confianza_extraccion = "completado", 1.0
        db.commit()
        return {"corregido": _doc(d)}
    return {"error": "Herramienta desconocida"}


def llamar_llm(mensajes: list[dict]) -> dict:
    r = httpx.post(config.GROQ_URL, headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"}, timeout=40,
                   json={"model": config.GROQ_MODEL, "messages": mensajes, "tools": TOOLS, "tool_choice": "auto", "temperature": 0.2})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]


def resumen_sin_llm(db: Session, c: Contratista) -> str:
    """Respuesta de respaldo (sin modelo): solo datos reales de la base."""
    r = clasificar(c.documentos)
    lineas = [f"Nivel de homologación (criterios de ejemplo): {r['nivel']}. Riesgo: {r['riesgo']['nivel']}."]
    lineas += [f"• {m}" for m in r["riesgo"]["motivos"]]
    lineas.append("Envíe por aquí la foto o PDF de un documento para registrarlo.")
    return "\n".join(lineas)


def responder(db: Session, c: Contratista, texto: str) -> str:
    historial = db.query(Mensaje).filter_by(contratista_id=c.id).order_by(Mensaje.id.desc()).limit(10).all()[::-1]
    db.add(Mensaje(contratista_id=c.id, rol="user", contenido=texto))
    db.commit()
    if not config.GROQ_API_KEY:
        out = resumen_sin_llm(db, c)
    else:
        msgs = [{"role": "system", "content": SISTEMA.format(hoy=date.today().strftime("%d/%m/%Y"), empresa=c.nombre)}]
        msgs += [{"role": m.rol, "content": m.contenido} for m in historial] + [{"role": "user", "content": texto}]
        out = None
        try:
            for _ in range(4):
                m = llamar_llm(msgs)
                if not m.get("tool_calls"):
                    out = (m.get("content") or "").strip()
                    break
                msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": m["tool_calls"]})
                for tc in m["tool_calls"]:
                    try:
                        args = json.loads(tc["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    res = ejecutar_herramienta(db, c, tc["function"]["name"], args)
                    msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(res, ensure_ascii=False)})
        except Exception as e:
            log.warning("Fallo del modelo: %s", e)
        out = out or resumen_sin_llm(db, c)
    db.add(Mensaje(contratista_id=c.id, rol="assistant", contenido=out))
    db.commit()
    return out
