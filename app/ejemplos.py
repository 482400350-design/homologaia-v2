"""Genera documentos de EJEMPLO FICTICIOS (imágenes) para probar el sistema sin depender de papeles reales.
Cada imagen lleva un banner rojo y un pie que dicen que no es un documento real. No imitan logos ni formatos oficiales."""
import io
from datetime import date, timedelta

from PIL import Image, ImageDraw, ImageFont

FUENTES = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVuSans.ttf"]
FUENTES_B = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf"]

# tipo: (días hasta el vencimiento, título, líneas de cuerpo)
EJEMPLOS = {
    "poliza_seguro": (46, "POLIZA DE SEGURO DE RESPONSABILIDAD CIVIL", [
        "Aseguradora: Seguros Ficticios del Norte", "Numero de poliza: EJ-000123",
        "Asegurado: Transportes Demo de Zacatecas SA de CV", "Suma asegurada: $5,000,000.00 MXN"]),
    "constancia_stps": (200, "CONSTANCIA DE CUMPLIMIENTO NOM-STPS", [
        "Materia: Seguridad y salud en el trabajo (STPS)", "Centro de trabajo: Taller Demo de Zacatecas",
        "Empresa: Transportes Demo de Zacatecas SA de CV"]),
    "opinion_imss": (30, "OPINION DE CUMPLIMIENTO IMSS", [
        "Obligaciones en materia de seguridad social (IMSS)", "Resultado: POSITIVO (ejemplo)",
        "Empresa: Transportes Demo de Zacatecas SA de CV"]),
    "opinion_sat": (120, "OPINION DEL CUMPLIMIENTO 32-D", [
        "Obligaciones fiscales (SAT)", "Resultado: POSITIVO (ejemplo)",
        "Empresa: Transportes Demo de Zacatecas SA de CV"]),
    "permiso_ambiental": (400, "PERMISO AMBIENTAL", [
        "Manifestacion de impacto ambiental (SEMARNAT)", "Manejo de residuos peligrosos",
        "Empresa: Transportes Demo de Zacatecas SA de CV"]),
}
NOMBRES = {"poliza_seguro": "póliza de seguro", "constancia_stps": "constancia STPS", "opinion_imss": "opinión IMSS",
           "opinion_sat": "opinión SAT", "permiso_ambiental": "permiso ambiental"}


def _fuente(rutas, tam):
    for r in rutas:
        try:
            return ImageFont.truetype(r, tam)
        except Exception:
            pass
    return ImageFont.load_default(size=tam)


def _f(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def generar(tipo: str, hoy: date | None = None) -> bytes:
    dias, titulo, cuerpo = EJEMPLOS[tipo]
    hoy = hoy or date.today()
    venc, emi = hoy + timedelta(days=dias), hoy - timedelta(days=365 - dias)
    W, H = 1400, 1100
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    B, R, S = _fuente(FUENTES_B, 42), _fuente(FUENTES, 34), _fuente(FUENTES_B, 30)
    d.rectangle([20, 20, W - 20, H - 20], outline="black", width=4)
    d.rectangle([20, 20, W - 20, 105], fill=(190, 30, 30))
    d.text((50, 42), "DOCUMENTO DE EJEMPLO FICTICIO - SOLO PARA PRUEBAS", font=S, fill="white")
    d.text((50, 150), titulo, font=B, fill="black")
    y = 260
    for l in cuerpo:
        d.text((50, y), l, font=R, fill="black")
        y += 80
    d.text((50, y + 20), f"Fecha de emision: {_f(emi)}", font=R, fill="black")
    d.text((50, y + 100), f"Vigencia hasta: {_f(venc)}", font=R, fill="black")
    d.text((50, H - 100), "Muestra inventada. No es un documento real ni tiene validez.", font=S, fill=(190, 30, 30))
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()
