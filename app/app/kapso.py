"""WhatsApp vía Kapso: enviar texto con su API (compatible con la Cloud API de Meta)."""
import logging

import httpx

from . import config

log = logging.getLogger("homologaia.kapso")


def enviar(telefono: str, texto: str) -> bool:
    """telefono: solo dígitos con lada de país (por ejemplo 524581103865)."""
    if not (config.KAPSO_API_KEY and config.KAPSO_PHONE_NUMBER_ID):
        log.warning("Kapso no configurado")
        return False
    try:
        r = httpx.post(
            f"{config.KAPSO_API_URL}/{config.KAPSO_PHONE_NUMBER_ID}/messages",
            headers={"X-API-Key": config.KAPSO_API_KEY, "Content-Type": "application/json"},
            json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": telefono.lstrip("+"),
                  "type": "text", "text": {"preview_url": False, "body": texto[:4000]}},
            timeout=20)
        if r.status_code >= 300:
            log.warning("Kapso rechazó el envío (%s): %s", r.status_code, r.text[:200])
            return False
        return True
    except httpx.HTTPError as e:
        log.warning("Error enviando por Kapso: %s", e)
        return False
