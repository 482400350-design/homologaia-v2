# HomologaIA API

Backend de HomologaIA: recibe los documentos que los contratistas mandan por WhatsApp, extrae tipo y fechas
(OCR + reglas), clasifica el nivel de homologación con un motor de reglas explicable, calcula el riesgo y
genera los avisos de vencimiento.

> Los criterios de homologación (`app/reglas.py`) son un **ejemplo provisional**, no requisitos oficiales de Peñoles.

## Qué hace cada módulo (de tu documento de diseño)
| Módulo | Archivo | Estado |
|---|---|---|
| 1. Extracción de documentos | `app/ocr.py`, `app/extraccion.py` | Tesseract + extracción por reglas/regex (ligera). El NER con Transformers puede sustituir `extraer_campos`. |
| 2. Motor de reglas (niveles) | `app/reglas.py` | Completo, explica cada regla aplicada |
| 3. Riesgo de incumplimiento | `app/reglas.py` | **Por reglas** (`metodo: "reglas"`). El modelo Random Forest necesita datos históricos que aún no existen. |

## Correr local
```bash
pip install -r requirements.txt            # y tener tesseract-ocr instalado
API_KEY=mi-clave uvicorn app.main:app --reload
pytest                                      # pruebas
```
Docs interactivas en `/docs`. Autenticación: header `X-API-Key`.

## Desplegar en Render (gratis)
1. Crea una base **Postgres gratis en Neon o Supabase** (la de Render gratis expira a los 30 días) y copia su cadena de conexión.
2. Sube esta carpeta a un repositorio de GitHub.
3. En Render: *New → Blueprint* (lee `render.yaml`) o *New → Web Service → Docker*.
4. Variables de entorno: las de la sección de abajo.
5. Tu URL real será `https://<nombre>.onrender.com`. Ponla en `servers` de `openapi.yaml` y en Twilio (paso del webhook).

Limitaciones del plan gratis: el servicio se duerme tras 15 min sin tráfico (la primera respuesta tarda ~1 min) y los
archivos subidos no persisten entre reinicios (el texto OCR y los datos extraídos sí quedan en la base).
Antes de la demo abre `/health` un minuto antes para "despertarlo".

## Cómo funciona con WhatsApp (Twilio + Llama)
1. Twilio recibe el mensaje y lo manda a `POST /whatsapp/twilio` (webhook).
2. Si trae foto/PDF: se descarga, se lee con OCR, se guarda y se le responde qué se detectó.
3. Si es texto: el agente (Llama en Groq) contesta usando SOLO las herramientas `consultar_documentos`,
   `consultar_homologacion` y `corregir_ultimo_documento`. El contratista se fija por el teléfono.
4. Avisos: un cron diario (cron-job.org) llama `POST /avisos/enviar-pendientes` con el header `X-API-Key`.
   En el sandbox de Twilio solo se puede escribir primero dentro de las 24 h posteriores al último mensaje del usuario.

## Chat web (el más sencillo: sin cuentas externas)
Abre `https://TU-APP.onrender.com/chat`. Ahí escribes preguntas, adjuntas fotos/PDF con 📎 o cargas documentos de ejemplo
ficticios con un clic. A la derecha se ve en vivo el nivel, el riesgo, los documentos y las reglas aplicadas.
Si defines `CHAT_CODIGO` en Render, la página pide ese código de acceso (recomendado después de la demo).

## Alternativa: Telegram (gratis, sin trámites)
1. En Telegram habla con `@BotFather`, escribe `/newbot`, elige nombre y usuario; te da un **token**.
2. En Render agrega `TELEGRAM_BOT_TOKEN` con ese token (y `PUBLIC_URL`). Al reiniciar, el backend registra solo el webhook `/telegram/webhook`.
3. Abre tu bot en Telegram, escribe /start, manda fotos/PDF y haz preguntas.

## Variables de entorno
`API_KEY`, `DATABASE_URL` (SQLite local por defecto), `PUBLIC_URL`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_WHATSAPP_FROM`, `CHAT_CODIGO` (opcional), `TELEGRAM_BOT_TOKEN`, `GROQ_API_KEY`, `GROQ_MODEL`, `AUTO_REGISTRO`, `UPLOAD_DIR`, `OCR_LANG`, `MAX_UPLOAD_MB`.

## Notas
- Los teléfonos se comparan por sus últimos 10 dígitos (WhatsApp en México a veces antepone `521`); los avisos salen con `+52`.
- Cambia `API_KEY` por una clave larga; sin ella cualquiera con la URL podría usar la API.
