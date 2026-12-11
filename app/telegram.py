"""Telegram Bot API: enviar mensajes, descargar archivos y registrar el webhook."""
import hashlib
import logging

import httpx

from . import config

log = logging.getLogger("homologaia.telegram")
API = "https://api.telegram.org"


def secreto() -> str:
    """Secreto que Telegram nos reenvía en cada petición para comprobar que viene de Telegram."""
    return hashlib.sha256(("hl:" + config.TELEGRAM_BOT_TOKEN).encode()).hexdigest()[:32]


def enviar(chat_id: str | int, texto: str) -> bool:
    if not config.TELEGRAM_BOT_TOKEN:
        log.warning("Telegram no configurado")
        return False
    try:
        r = httpx.post(f"{API}/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
                       json={"chat_id": int(chat_id), "text": texto[:4000]}, timeout=20)
        if r.status_code >= 300:
            log.warning("Telegram rechazó el envío (%s): %s", r.status_code, r.text[:200])
            return False
        return True
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Error enviando por Telegram: %s", e)
        return False


def descargar(file_id: str) -> bytes:
    r = httpx.get(f"{API}/bot{config.TELEGRAM_BOT_TOKEN}/getFile", params={"file_id": file_id}, timeout=20)
    r.raise_for_status()
    ruta = r.json()["result"]["file_path"]
    f = httpx.get(f"{API}/file/bot{config.TELEGRAM_BOT_TOKEN}/{ruta}", timeout=40)
    f.raise_for_status()
    return f.content


def registrar_webhook() -> bool:
    """Se llama al arrancar: así no hay que configurar nada a mano."""
    if not (config.TELEGRAM_BOT_TOKEN and config.PUBLIC_URL):
        return False
    try:
        r = httpx.post(f"{API}/bot{config.TELEGRAM_BOT_TOKEN}/setWebhook", timeout=20,
                       json={"url": f"{config.PUBLIC_URL}/telegram/webhook", "secret_token": secreto(),
                             "allowed_updates": ["message"]})
        log.info("setWebhook: %s", r.text[:200])
        return r.status_code < 300
    except httpx.HTTPError as e:
        log.warning("No se pudo registrar el webhook de Telegram: %s", e)
        return False
