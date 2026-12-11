import io
import os
import warnings
import tempfile
from datetime import date, timedelta

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/t.db"
os.environ["UPLOAD_DIR"] = f"{_tmp}/up"
os.environ["API_KEY"] = "k"

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from app import main  # noqa: E402
from app.extraccion import extraer_campos  # noqa: E402

client = TestClient(main.app)
H = {"X-API-Key": "k"}


def fmt(d):
    return d.strftime("%d/%m/%Y")


def imagen(lineas):
    img = Image.new("RGB", (1400, 80 + 70 * len(lineas)), "white")
    dr = ImageDraw.Draw(img)
    try:
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 40)
    except Exception:
        f = ImageFont.load_default()
    for i, l in enumerate(lineas):
        dr.text((40, 40 + 70 * i), l, fill="black", font=f)
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def test_auth():
    assert client.get("/contratistas?telefono=4921234567").status_code == 401
    assert client.get("/health").status_code == 200


def test_extraccion_textual():
    t = f"INSTITUTO MEXICANO DEL SEGURO SOCIAL\nOpinión de cumplimiento 32-D\nFecha de emisión: 01 de marzo de 2026\nVigencia hasta: 31 de mayo de 2026"
    c = extraer_campos(t)
    assert c["tipo"] == "opinion_imss" and c["fecha_vencimiento"] == date(2026, 5, 31)
    assert c["fecha_emision"] == date(2026, 3, 1) and c["emisor"] == "IMSS"
    p = extraer_campos("Seguros Atlas póliza 123 Vigencia del 01/03/2026 al 01/03/2027 suma asegurada")
    assert p["tipo"] == "poliza_seguro" and p["fecha_vencimiento"] == date(2027, 3, 1)


def test_flujo_completo(monkeypatch):
    r = client.post("/contratistas", headers=H, json={"nombre": "Voladuras del Norte", "telefonos": ["+52 1 492 123 4567"]})
    assert r.status_code == 201
    cid = r.json()["id"]
    # búsqueda por teléfono con distinto formato (521...)
    assert client.get("/contratistas", headers=H, params={"telefono": "+524921234567"}).json()["id"] == cid
    assert client.get("/contratistas", headers=H, params={"telefono": "4929999999"}).status_code == 404
    assert client.post("/contratistas", headers=H, json={"nombre": "X", "telefonos": ["4921234567"]}).status_code == 409

    hoy = date.today()
    venc = hoy + timedelta(days=20)
    png = imagen(["OPINION DEL CUMPLIMIENTO IMSS", f"Fecha de emision: {fmt(hoy - timedelta(days=100))}",
                  f"Vigencia hasta: {fmt(venc)}"])
    r = client.post("/documentos", headers=H, data={"telefono": "4921234567"},
                    files={"archivo": ("a.png", png, "image/png")})
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["tipo"] == "opinion_imss", d
    assert d["fecha_vencimiento"] == venc.isoformat() and d["estado"] == "por_vencer"
    assert d["ocr_estado"] == "completado"

    # desde-url (simulando la URL del archivo)
    class R:
        content = imagen(["CONSTANCIA STPS", f"Emision: {fmt(hoy)}", f"Vigencia hasta: {fmt(hoy + timedelta(days=300))}"])
        headers = {"content-type": "image/png"}
        def raise_for_status(self): pass
    visto = {}
    def falso_get(url, headers=None, **kw):
        visto["h"] = headers
        return R()
    monkeypatch.setattr(main.httpx, "get", falso_get)
    r = client.post("/documentos/desde-url", headers=H, json={"media_url": "https://api.twilio.com/m/x.png", "telefono": "+5214921234567"})
    assert r.status_code == 202 and r.json()["tipo"] == "constancia_stps", r.text
    stps_id = r.json()["id"]
    assert client.post("/documentos/desde-url", headers=H, json={"media_url": "http://x/y", "telefono": "4921234567"}).status_code == 422

    # corrección manual
    r = client.patch(f"/documentos/{d['id']}", headers=H, json={"fecha_vencimiento": (hoy - timedelta(days=1)).isoformat()})
    assert r.json()["estado"] == "vencido"

    # homologación explicable
    h = client.get(f"/contratistas/{cid}/homologacion", headers=H).json()
    assert h["nivel"] == "En desarrollo" and h["criterios_provisionales"] is True
    assert h["riesgo"]["nivel"] == "alto" and any("vencido" in m for m in h["riesgo"]["motivos"])
    assert len(h["reglas_aplicadas"]) == 3

    client.patch(f"/documentos/{stps_id}", headers=H, json={"fecha_vencimiento": (hoy + timedelta(days=10)).isoformat()})

    # avisos: se generan una sola vez por documento y umbral
    a = client.get("/avisos", headers=H).json()
    assert {x["tipo"] for x in a} == {"vencido", "por_vencer"}
    assert all(x["telefono_whatsapp"] == "+524921234567" for x in a)
    assert len(client.get("/avisos", headers=H).json()) == len(a)
    assert client.post(f"/avisos/{a[0]['id']}/enviado", headers=H).status_code == 200
    assert len(client.get("/avisos", headers=H).json()) == len(a) - 1

    # plazos
    p = client.put("/config/plazos-aviso", headers=H, json={"dias_antes": [45, 10], "avisar_al_vencer": False}).json()
    assert p["dias_antes"] == [45, 10]
    assert client.get("/documentos", headers=H, params={"contratista_id": cid, "estado": "vencido"}).json()[0]["id"] == d["id"]


def test_formato_no_soportado():
    c = client.post("/contratistas", headers=H, json={"nombre": "Y", "telefonos": ["4925550000"]}).json()
    r = client.post("/documentos", headers=H, data={"telefono": "4925550000"}, files={"archivo": ("a.txt", b"hola", "text/plain")})
    assert r.status_code == 415


# ---------- WhatsApp (Twilio) + agente ----------
def test_webhook_whatsapp(monkeypatch):
    from app import agente, config, whatsapp
    enviados = []
    monkeypatch.setattr(whatsapp, "enviar", lambda a, t: enviados.append((a, t)) or True)
    monkeypatch.setattr(config, "AUTO_REGISTRO", False)

    # número no registrado
    r = client.post("/whatsapp/twilio", data={"From": "whatsapp:+5214927770000", "Body": "hola", "NumMedia": "0"})
    assert r.status_code == 200 and "no está registrada" in enviados[-1][1]

    # registro automático + documento por foto
    monkeypatch.setattr(config, "AUTO_REGISTRO", True)
    hoy = date.today()
    png = imagen(["CONSTANCIA STPS", f"Vigencia hasta: {fmt(hoy + timedelta(days=25))}"])

    class R:
        content, headers = png, {"content-type": "image/png"}
        def raise_for_status(self): pass
    monkeypatch.setattr(main.httpx, "get", lambda url, **kw: R())
    client.post("/whatsapp/twilio", data={"From": "whatsapp:+5214927770000", "ProfileName": "Minera Demo", "Body": "",
                                          "NumMedia": "1", "MediaUrl0": "https://api.twilio.com/m/1", "MediaContentType0": "image/png"})
    assert any("Recibí su Constancia STPS" in t for _, t in enviados), enviados

    # texto: el modelo llama a una herramienta y luego contesta con sus datos
    pasos = iter([
        {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {"name": "consultar_homologacion", "arguments": "{}"}}]},
        {"role": "assistant", "content": "Está en nivel En desarrollo."},
    ])
    vistos = []
    def falso_llm(msgs):
        vistos.append(msgs)
        return next(pasos)
    monkeypatch.setattr(config, "GROQ_API_KEY", "x")
    monkeypatch.setattr(agente, "llamar_llm", falso_llm)
    client.post("/whatsapp/twilio", data={"From": "whatsapp:+5214927770000", "Body": "¿En qué nivel estoy?", "NumMedia": "0"})
    assert enviados[-1][1] == "Está en nivel En desarrollo."
    herramienta = [m for m in vistos[-1] if m["role"] == "tool"][0]["content"]
    assert "En desarrollo" in herramienta and "criterios_provisionales" in herramienta

    # si el modelo falla, responde con datos reales (sin inventar)
    def roto(msgs): raise RuntimeError("caído")
    monkeypatch.setattr(agente, "llamar_llm", roto)
    client.post("/whatsapp/twilio", data={"From": "whatsapp:+5214927770000", "Body": "resumen", "NumMedia": "0"})
    assert "Nivel de homologación" in enviados[-1][1]


def test_firma_twilio(monkeypatch):
    import base64, hashlib, hmac
    from app import config, whatsapp
    monkeypatch.setattr(config, "TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setattr(config, "PUBLIC_URL", "https://x.onrender.com")
    params = {"From": "whatsapp:+521", "Body": "hola"}
    url = "https://x.onrender.com/whatsapp/twilio"
    firma = base64.b64encode(hmac.new(b"tok", (url + "BodyholaFromwhatsapp:+521").encode(), hashlib.sha1).digest()).decode()
    assert whatsapp.firma_valida(url, params, firma)
    assert not whatsapp.firma_valida(url, params, "mala")
    assert client.post("/whatsapp/twilio", data=params).status_code == 403


def test_enviar_pendientes(monkeypatch):
    from app import whatsapp
    monkeypatch.setattr(whatsapp, "enviar", lambda a, t: True)
    r = client.post("/avisos/enviar-pendientes", headers=H)
    assert r.status_code == 200 and r.json()["fallidos"] == 0


# ---------- Telegram ----------
def test_telegram(monkeypatch):
    from app import agente, config, telegram
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setattr(config, "AUTO_REGISTRO", True)
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    out = []
    monkeypatch.setattr(telegram, "enviar", lambda c, t: out.append((c, t)) or True)
    H2 = {"X-Telegram-Bot-Api-Secret-Token": telegram.secreto()}

    assert client.post("/telegram/webhook", json={}, headers={"X-Telegram-Bot-Api-Secret-Token": "x"}).status_code == 403
    r = client.post("/telegram/webhook", headers=H2, json={"message": {"chat": {"id": 555}, "from": {"first_name": "Dani"}, "text": "/start"}})
    assert r.status_code == 200 and "Lo registré" in out[0][1]

    hoy = date.today()
    monkeypatch.setattr(telegram, "descargar", lambda fid: imagen(["OPINION DEL CUMPLIMIENTO SAT", f"Vigencia hasta: {fmt(hoy + timedelta(days=200))}"]))
    client.post("/telegram/webhook", headers=H2, json={"message": {"chat": {"id": 555}, "from": {"first_name": "Dani"},
                "photo": [{"file_id": "a"}, {"file_id": "b"}]}})
    assert "Recibí su Opinión de cumplimiento SAT" in out[-1][1], out

    client.post("/telegram/webhook", headers=H2, json={"message": {"chat": {"id": 555}, "from": {"first_name": "Dani"}, "text": "¿en qué nivel estoy?"}})
    assert "Nivel de homologación" in out[-1][1] and out[-1][0] == 555


# ---------- Chat web ----------
def test_chat_web(monkeypatch):
    from app import config
    monkeypatch.setattr(config, "GROQ_API_KEY", "")
    monkeypatch.setattr(config, "CHAT_CODIGO", "")
    assert "HomologaIA" in client.get("/chat").text
    cfg = client.get("/chat/config").json()
    assert len(cfg["ejemplos"]) == 5 and not cfg["requiere_codigo"]
    png = client.get("/chat/ejemplo/poliza_seguro.png")
    assert png.status_code == 200 and png.content[:4] == b"\x89PNG"
    assert client.get("/chat/ejemplo/nada.png").status_code == 404

    s = "sesion-prueba-001"
    assert client.get("/chat/estado", params={"sesion": s}).json() == {"registrado": False}
    assert client.post("/chat/mensaje", json={"sesion": "x", "texto": "hola"}).status_code == 422

    r = client.post("/chat/cargar-ejemplo", json={"sesion": s, "empresa": "Minera Demo", "tipos": list(cfg["ejemplos"])})
    assert r.status_code == 200, r.text
    msgs = " ".join(r.json()["mensajes"])
    for nombre in ["póliza de seguro", "constancia STPS", "opinión IMSS", "opinión SAT", "permiso ambiental"]:
        assert nombre in msgs
    e = client.get("/chat/estado", params={"sesion": s}).json()
    assert e["registrado"] and e["empresa"] == "Minera Demo" and len(e["documentos"]) == 5
    assert all(d["estado"] in ("vigente", "por_vencer") for d in e["documentos"]), e["documentos"]
    assert e["nivel"] == "Visionario" and e["faltantes"] == []   # 5 documentos con vigencia, alguno por vencer

    # sin modelo de lenguaje: responde con datos reales
    r = client.post("/chat/mensaje", json={"sesion": s, "texto": "¿en qué nivel estoy?"})
    assert "Visionario" in r.json()["mensajes"][-1]

    # código de acceso
    monkeypatch.setattr(config, "CHAT_CODIGO", "secreto")
    assert client.post("/chat/mensaje", json={"sesion": s, "texto": "hola"}).status_code == 401
    assert client.post("/chat/mensaje", json={"sesion": s, "texto": "hola"}, headers={"X-Chat-Codigo": "secreto"}).status_code == 200
