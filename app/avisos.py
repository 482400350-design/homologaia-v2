from datetime import date, datetime
from sqlalchemy.orm import Session
from . import config
from .models import Aviso, Config, Documento, Contratista
from .reglas import ETIQUETA
import json


def get_plazos(db: Session) -> dict:
    c = db.get(Config, "plazos_aviso")
    if c:
        return json.loads(c.valor)
    return {"dias_antes": config.PLAZOS_AVISO_DEFAULT, "avisar_al_vencer": True}


def set_plazos(db: Session, dias_antes: list[int], avisar_al_vencer: bool) -> dict:
    datos = {"dias_antes": sorted(set(dias_antes), reverse=True), "avisar_al_vencer": avisar_al_vencer}
    c = db.get(Config, "plazos_aviso") or Config(clave="plazos_aviso", valor="")
    c.valor = json.dumps(datos)
    db.add(c)
    db.commit()
    return datos


def generar_avisos(db: Session, hoy: date | None = None) -> int:
    """Crea los avisos que correspondan hoy. Es idempotente: un aviso por (documento, umbral).
    El umbral es el menor plazo configurado que cubra los días restantes (robusto si un día no se corre)."""
    hoy = hoy or date.today()
    plazos = get_plazos(db)
    umbrales = sorted(plazos["dias_antes"])
    creados = 0
    docs = db.query(Documento).filter(Documento.fecha_vencimiento.isnot(None)).all()
    # solo el documento más reciente de cada tipo por contratista
    ultimos: dict[tuple, Documento] = {}
    for d in docs:
        k = (d.contratista_id, d.tipo)
        if k not in ultimos or d.fecha_vencimiento > ultimos[k].fecha_vencimiento:
            ultimos[k] = d
    for d in ultimos.values():
        dias = (d.fecha_vencimiento - hoy).days
        if dias < 0:
            if not plazos["avisar_al_vencer"]:
                continue
            tipo, umbral = "vencido", "vencido"
        else:
            cubre = [u for u in umbrales if dias <= u]
            if not cubre:
                continue
            tipo, umbral = "por_vencer", str(cubre[0])
        if db.query(Aviso).filter_by(documento_id=d.id, umbral=umbral).first():
            continue
        c = db.get(Contratista, d.contratista_id)
        if not c or not c.telefonos:
            continue
        et = ETIQUETA.get(d.tipo, d.tipo)
        if tipo == "vencido":
            msg = f"Aviso: su {et} venció el {d.fecha_vencimiento:%d/%m/%Y}. Envíe el documento renovado por este chat para mantener su homologación."
        else:
            msg = f"Aviso: su {et} vence en {dias} días ({d.fecha_vencimiento:%d/%m/%Y}). Envíe el documento renovado por este chat cuando lo tenga."
        db.add(Aviso(contratista_id=c.id, telefono_whatsapp=(c.telefonos[0].numero if c.telefonos[0].numero.startswith("tg:") else "+52" + c.telefonos[0].numero), documento_id=d.id,
                     tipo=tipo, umbral=umbral, dias_para_vencer=dias, mensaje=msg,
                     programado_para=datetime.utcnow()))
        creados += 1
    db.commit()
    return creados
