"""OCR con Tesseract. Si Tesseract no está disponible devuelve '' y el documento queda en revisión."""
import io
import logging

log = logging.getLogger("homologaia.ocr")


def texto_de_archivo(contenido: bytes, mime: str, lang: str = "spa+eng") -> str:
    try:
        import pytesseract
        from PIL import Image
    except Exception as e:  # pragma: no cover
        log.warning("OCR no disponible: %s", e)
        return ""
    try:
        if mime == "application/pdf" or contenido[:4] == b"%PDF":
            import fitz  # PyMuPDF

            partes = []
            with fitz.open(stream=contenido, filetype="pdf") as pdf:
                for pagina in list(pdf)[:6]:
                    t = pagina.get_text().strip()  # PDF con texto: no hace falta OCR
                    if len(t) < 30:
                        pix = pagina.get_pixmap(dpi=200)
                        img = Image.open(io.BytesIO(pix.tobytes("png")))
                        t = pytesseract.image_to_string(img, lang=_lang(lang))
                    partes.append(t)
            return "\n".join(partes)
        img = Image.open(io.BytesIO(contenido))
        img.load()
        return pytesseract.image_to_string(img, lang=_lang(lang))
    except Exception as e:
        log.warning("Fallo de OCR: %s", e)
        return ""


def _lang(lang: str) -> str:
    """Usa solo los idiomas realmente instalados para no fallar si falta 'spa'."""
    try:
        import pytesseract

        instalados = set(pytesseract.get_languages(config=""))
        ok = [l for l in lang.split("+") if l in instalados]
        return "+".join(ok) or "eng"
    except Exception:
        return "eng"
