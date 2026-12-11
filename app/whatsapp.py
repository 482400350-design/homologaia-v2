"""Twilio WhatsApp: validar firma del webhook y enviar mensajes."""
import base64
import hashlib
import hmac
import logging

import httpx

from . import config

log = logging.getLogger("homologaia.whatsapp")


def firma_valida(url: str, params: dict, firma: str | None) -> bool:
    """Twilio firma cada webhook: HMAC-SHA1(auth_token, url + parámetros ordenados)."""
    if not config.TWILIO_AUTH_TOKEN or not config.PUBLIC_URL:
        log.warning("Firma de Twilio NO validada (faltan TWILIO_AUTH_TOKEN o PUBLIC_URL)")
        return True
    base = url + "".join(f"{k}{params[k]}" for k in sorted(params))
    esperada = base64.b64encode(hmac.new(config.TWILIO_AUTH_TOKEN.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return bool(firma) and hmac.compare_digest(esperada, firma)


def a_whatsapp(numero: str) -> str:
    n = numero if numero.startswith("whatsapp:") else f"whatsapp:{numero}"
    return n


def enviar(a: str, texto: str) -> bool:
    """Envía un mensaje de WhatsApp. Devuelve True si Twilio lo aceptó."""
    if not (config.TWILIO_ACCOUNT_SID and config.TWILIO_AUTH_TOKEN):
        log.warning("Twilio no configurado; mensaje no enviado: %s", texto[:60])
        return False
    try:
        r = httpx.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{config.TWILIO_ACCOUNT_SID}/Messages.json",
            auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN),
            data={"From": config.TWILIO_WHATSAPP_FROM, "To": a_whatsapp(a), "Body": texto[:1500]},
            timeout=20,
        )
        if r.status_code >= 300:
            log.warning("Twilio rechazó el envío (%s): %s", r.status_code, r.text[:200])
            return False
        return True
    except httpx.HTTPError as e:
        log.warning("Error enviando por Twilio: %s", e)
        return False
