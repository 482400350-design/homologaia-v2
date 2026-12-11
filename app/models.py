import uuid
from datetime import date, datetime
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base


def _id() -> str:
    return str(uuid.uuid4())


class Contratista(Base):
    __tablename__ = "contratistas"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    nombre: Mapped[str] = mapped_column(String)
    rfc: Mapped[str | None] = mapped_column(String, nullable=True)
    telefonos: Mapped[list["Telefono"]] = relationship(back_populates="contratista", cascade="all, delete-orphan")
    documentos: Mapped[list["Documento"]] = relationship(back_populates="contratista", cascade="all, delete-orphan")


class Telefono(Base):
    """Teléfonos de WhatsApp autorizados por contratista (varias personas pueden escribir)."""
    __tablename__ = "telefonos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contratista_id: Mapped[str] = mapped_column(ForeignKey("contratistas.id"))
    numero: Mapped[str] = mapped_column(String, index=True)  # últimos 10 dígitos
    contratista: Mapped[Contratista] = relationship(back_populates="telefonos")


class Documento(Base):
    __tablename__ = "documentos"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    contratista_id: Mapped[str] = mapped_column(ForeignKey("contratistas.id"), index=True)
    tipo: Mapped[str] = mapped_column(String, default="otro")
    fecha_emision: Mapped[date | None] = mapped_column(Date, nullable=True)
    fecha_vencimiento: Mapped[date | None] = mapped_column(Date, nullable=True)
    emisor: Mapped[str | None] = mapped_column(String, nullable=True)
    ocr_estado: Mapped[str] = mapped_column(String, default="en_proceso")
    confianza_extraccion: Mapped[float] = mapped_column(Float, default=0.0)
    archivo: Mapped[str | None] = mapped_column(String, nullable=True)
    texto_ocr: Mapped[str | None] = mapped_column(Text, nullable=True)
    creado: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    contratista: Mapped[Contratista] = relationship(back_populates="documentos")


class Aviso(Base):
    __tablename__ = "avisos"
    id: Mapped[str] = mapped_column(String, primary_key=True, default=_id)
    contratista_id: Mapped[str] = mapped_column(String, index=True)
    telefono_whatsapp: Mapped[str] = mapped_column(String)
    documento_id: Mapped[str] = mapped_column(String, index=True)
    tipo: Mapped[str] = mapped_column(String)  # por_vencer | vencido
    umbral: Mapped[str] = mapped_column(String)  # "60", "30", ... o "vencido" (evita duplicados)
    dias_para_vencer: Mapped[int] = mapped_column(Integer)
    mensaje: Mapped[str] = mapped_column(Text)
    programado_para: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    enviado: Mapped[bool] = mapped_column(Boolean, default=False)


class Config(Base):
    __tablename__ = "config"
    clave: Mapped[str] = mapped_column(String, primary_key=True)
    valor: Mapped[str] = mapped_column(Text)


class Mensaje(Base):
    """Historial reciente de la conversación de cada contratista (para dar contexto al agente)."""
    __tablename__ = "mensajes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contratista_id: Mapped[str] = mapped_column(String, index=True)
    rol: Mapped[str] = mapped_column(String)  # user | assistant
    contenido: Mapped[str] = mapped_column(Text)
    creado: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
