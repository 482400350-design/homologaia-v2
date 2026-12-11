"""Motor de reglas de homologación (sistema experto, explicable) y riesgo por reglas.

IMPORTANTE: los criterios de nivel son un EJEMPLO PROVISIONAL, no requisitos oficiales de Peñoles.
Para cambiarlos basta con editar este archivo; cada decisión devuelve la regla que la causó."""
from datetime import date

REQUERIDOS = ["poliza_seguro", "constancia_stps", "opinion_imss", "opinion_sat", "permiso_ambiental"]
CRITICOS = ["constancia_stps", "opinion_imss"]
DIAS_POR_VENCER = 60  # un documento con menos días que esto se considera "por vencer"

ETIQUETA = {
    "poliza_seguro": "Póliza de seguro", "constancia_stps": "Constancia STPS",
    "opinion_imss": "Opinión de cumplimiento IMSS", "opinion_sat": "Opinión de cumplimiento SAT",
    "permiso_ambiental": "Permiso ambiental", "otro": "Otro documento",
}


def estado_documento(venc: date | None, hoy: date | None = None, limite: int = DIAS_POR_VENCER) -> str:
    hoy = hoy or date.today()
    if venc is None:
        return "pendiente_revision"
    if venc < hoy:
        return "vencido"
    return "por_vencer" if (venc - hoy).days <= limite else "vigente"


def vigentes_por_tipo(documentos, hoy: date | None = None) -> dict:
    """Por cada tipo requerido, el documento más reciente (mayor vencimiento) y su estado."""
    hoy = hoy or date.today()
    res = {}
    for tipo in REQUERIDOS:
        docs = [d for d in documentos if d.tipo == tipo and d.fecha_vencimiento]
        if not docs:
            res[tipo] = {"documento": None, "estado": "faltante", "dias": None}
            continue
        d = max(docs, key=lambda x: x.fecha_vencimiento)
        res[tipo] = {"documento": d, "estado": estado_documento(d.fecha_vencimiento, hoy),
                     "dias": (d.fecha_vencimiento - hoy).days}
    return res


def clasificar(documentos, hoy: date | None = None) -> dict:
    """Nivel + reglas aplicadas + riesgo. Todo con explicación."""
    hoy = hoy or date.today()
    est = vigentes_por_tipo(documentos, hoy)
    n_ok = [t for t, e in est.items() if e["estado"] in ("vigente", "por_vencer")]
    n_vigente = [t for t, e in est.items() if e["estado"] == "vigente"]
    criticos_ok = all(est[c]["estado"] in ("vigente", "por_vencer") for c in CRITICOS)
    pct = round(100 * len(n_ok) / len(REQUERIDOS))

    reglas = [
        {"regla": "R1 Competitivo: los 5 documentos requeridos vigentes y ninguno por vencer",
         "cumple": len(n_vigente) == 5,
         "explicacion": f"{len(n_vigente)} de 5 documentos vigentes sin vencimiento próximo"},
        {"regla": "R2 Visionario: los 5 documentos requeridos con vigencia (aunque alguno esté por vencer)",
         "cumple": len(n_ok) == 5, "explicacion": f"{len(n_ok)} de 5 documentos con vigencia"},
        {"regla": "R3 Productivo: al menos 3 documentos vigentes e incluir STPS e IMSS",
         "cumple": len(n_ok) >= 3 and criticos_ok,
         "explicacion": f"{len(n_ok)} documentos con vigencia; STPS e IMSS {'vigentes' if criticos_ok else 'NO vigentes'}"},
    ]
    if reglas[0]["cumple"]:
        nivel = "Competitivo"
    elif reglas[1]["cumple"]:
        nivel = "Visionario"
    elif reglas[2]["cumple"]:
        nivel = "Productivo"
    else:
        nivel = "En desarrollo"

    # Riesgo por reglas (no es un modelo estadístico: aún no hay datos históricos suficientes).
    motivos, puntos = [], 0
    for tipo, e in est.items():
        et = ETIQUETA[tipo]
        crit = tipo in CRITICOS
        if e["estado"] == "faltante":
            puntos += 3 if crit else 2
            motivos.append(f"Falta {et}")
        elif e["estado"] == "vencido":
            puntos += 3 if crit else 2
            motivos.append(f"{et} vencido")
        elif e["estado"] == "por_vencer":
            if e["dias"] <= 15:
                puntos += 2 if crit else 1
            else:
                puntos += 1 if crit else 0
            motivos.append(f"{et} vence en {e['dias']} días")
    riesgo = "alto" if puntos >= 3 else "medio" if puntos >= 1 else "bajo"
    return {"nivel": nivel, "pct": pct, "reglas": reglas,
            "riesgo": {"nivel": riesgo, "metodo": "reglas", "motivos": motivos or ["Sin hallazgos"]},
            "estados": est}
