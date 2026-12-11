"""Extracción de campos del texto OCR: tipo de documento, fechas y emisor.
Es una extracción por reglas/expresiones regulares (ligera, cabe en 512 MB). El NER con Transformers
del diseño original puede reemplazar a `extraer_campos` sin tocar el resto de la API."""
import re
import unicodedata
from datetime import date

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7,
         "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}

TIPOS = {
    "opinion_imss": ["imss", "instituto mexicano del seguro social", "32-d imss", "obligaciones en materia de seguridad social"],
    "opinion_sat": ["sat", "servicio de administracion tributaria", "opinion del cumplimiento", "32-d", "obligaciones fiscales"],
    "constancia_stps": ["stps", "secretaria del trabajo", "nom-0", "seguridad y salud en el trabajo", "constancia de habilidades"],
    "permiso_ambiental": ["semarnat", "profepa", "ambiental", "impacto ambiental", "residuos peligrosos"],
    "poliza_seguro": ["poliza", "aseguradora", "asegurado", "suma asegurada", "prima"],
}
EMISORES = {"opinion_imss": "IMSS", "opinion_sat": "SAT", "constancia_stps": "STPS", "permiso_ambiental": "SEMARNAT/PROFEPA"}

_F_NUM = r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})"
_F_ISO = r"(\d{4})-(\d{2})-(\d{2})"
_F_TXT = r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s+(?:de|del)\s+(\d{4})"
_ANY = re.compile(f"{_F_ISO}|{_F_NUM}|{_F_TXT}", re.I)

KW_VENC = ["vence", "vencimiento", "vigencia hasta", "valido hasta", "valida hasta", "fin de vigencia",
           "hasta el", "vigente hasta", "expira", "caduca"]
KW_EMI = ["emision", "emitido", "expedicion", "expedida", "expedido", "elaborad", "inicio de vigencia"]


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def _parse(m: re.Match) -> date | None:
    g = m.groups()
    try:
        if g[0]:  # ISO
            return date(int(g[0]), int(g[1]), int(g[2]))
        if g[3]:  # dd/mm/aaaa
            return date(int(g[5]), int(g[4]), int(g[3]))
        mes = MESES.get(_norm(g[7]))
        return date(int(g[8]), mes, int(g[6])) if mes else None
    except ValueError:
        return None


def _fechas(texto: str) -> list[tuple[int, int, date]]:
    out = []
    for m in _ANY.finditer(texto):
        d = _parse(m)
        if d and 2000 <= d.year <= 2100:
            out.append((m.start(), m.end(), d))
    return out


def detectar_tipo(texto: str) -> str:
    t = _norm(texto)
    mejor, puntos = "otro", 0
    for tipo, palabras in TIPOS.items():
        p = sum(1 for k in palabras if re.search(rf"\b{re.escape(k)}", t))
        if p > puntos:
            mejor, puntos = tipo, p
    return mejor


def extraer_campos(texto: str) -> dict:
    t = _norm(texto)
    tipo = detectar_tipo(texto)
    fechas = _fechas(texto)
    emision = venc = None

    # "del 01/03/2026 al 01/03/2027"
    rango = re.search(rf"del\s+({_F_NUM}|{_F_ISO}|{_F_TXT})\s+al\s+({_F_NUM}|{_F_ISO}|{_F_TXT})", texto, re.I)
    if rango:
        ds = _fechas(rango.group(0))
        if len(ds) >= 2:
            emision, venc = ds[0][2], ds[1][2]

    if not venc:
        tn = _norm(texto)
        for ini, fin, d in fechas:
            contexto = tn[max(0, ini - 45):ini]
            if venc is None and any(k in contexto for k in KW_VENC):
                venc = d
            elif emision is None and any(k in contexto for k in KW_EMI):
                emision = d
    confianza_fechas = 1.0
    if not venc and len(fechas) >= 2:  # sin palabras clave: la más lejana suele ser el vencimiento
        ds = sorted(d for _, _, d in fechas)
        emision = emision or ds[0]
        venc = ds[-1]
        confianza_fechas = 0.5

    emisor = EMISORES.get(tipo)
    if tipo == "poliza_seguro":
        palabra = r"[A-ZÁÉÍÓÚ][\w&.\-]*"
        m = (re.search(rf"((?:Seguros|Aseguradora)[ \t]+{palabra}(?:[ \t]+(?:del?|la|{palabra})){{0,3}})", texto)
             or re.search(rf"({palabra}(?:[ \t]+{palabra}){{0,2}}[ \t]+(?:Seguros|Aseguradora)\b)", texto))
        emisor = m.group(1).strip() if m else None

    conf = 0.0
    conf += 0.25 if tipo != "otro" else 0
    conf += 0.4 * confianza_fechas if venc else 0
    conf += 0.2 if emision else 0
    conf += 0.15 if emisor else 0
    return {
        "tipo": tipo,
        "fecha_emision": emision,
        "fecha_vencimiento": venc,
        "emisor": emisor,
        "confianza": round(min(conf, 1.0), 2),
        "completo": tipo != "otro" and venc is not None,
    }
