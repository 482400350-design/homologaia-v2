import os

API_KEY = os.getenv("API_KEY", "cambia-esta-clave")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./data/homologaia.db")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "./data/uploads")
# WhatsApp vía Twilio (sandbox o número propio)
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_WHATSAPP_FROM = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")  # número del sandbox
PUBLIC_URL = os.getenv("PUBLIC_URL", "").rstrip("/")  # https://tu-app.onrender.com (para validar la firma de Twilio)
# Telegram (alternativa gratuita a WhatsApp)
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
# WhatsApp vía Kapso
KAPSO_API_KEY = os.getenv("KAPSO_API_KEY", "")
KAPSO_PHONE_NUMBER_ID = os.getenv("KAPSO_PHONE_NUMBER_ID", "")
KAPSO_WEBHOOK_TOKEN = os.getenv("KAPSO_WEBHOOK_TOKEN", "")  # va en la URL del webhook: ?token=...
KAPSO_API_URL = os.getenv("KAPSO_API_URL", "https://api.kapso.ai/meta/whatsapp")
# Modelo de lenguaje (Llama en Groq, API compatible con OpenAI)
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
GROQ_URL = os.getenv("GROQ_URL", "https://api.groq.com/openai/v1/chat/completions")
# Demo: da de alta automáticamente a quien escriba por primera vez (en producción: "false")
AUTO_REGISTRO = os.getenv("AUTO_REGISTRO", "false").lower() == "true"
OCR_LANG = os.getenv("OCR_LANG", "spa+eng")
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))

# Plazos de aviso por defecto (días antes del vencimiento). Editables vía PUT /config/plazos-aviso.
PLAZOS_AVISO_DEFAULT = [60, 30, 15, 7]

if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

# Chat web: si se define, la página pide este código de acceso (recomendado tras la demo)
CHAT_CODIGO = os.getenv("CHAT_CODIGO", "")
