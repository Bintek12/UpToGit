#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import re
from pathlib import Path

import os
import sys
import asyncio
import logging
import io
import RPi.GPIO as GPIO
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    filters,
    ContextTypes,
)
from PIL import Image, ImageDraw, ImageFont
from enviar_correo_dinamico import enviar_reporte_email
import st7735
import json, os

# --- Modbus RTU---
from pymodbus.client import ModbusSerialClient
from pymodbus.exceptions import ModbusIOException, ConnectionException
# --- Modbus TCP---
from pymodbus.client import ModbusSerialClient, ModbusTcpClient
from pymodbus.exceptions import ModbusIOException, ConnectionException

# ---------- Configuración ----------
load_dotenv()
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.append(PROJECT_DIR)

# --- Pines de la TFT (ST7735) ---
TFT_DC  = 25
TFT_RST = 27
TFT_BL  = 18
TFT_CS  = 0
TFT_W   = 128
TFT_H   = 160

PWM_FREQ_HZ = 1000
BRILLO_INICIAL = 100
PINES_ESTADO = [19, 20, 21, 22, 23, 24]
PINES_CONTROL = [4, 5, 6, 12, 13, 16, 17]
ESTADO_FILE = "/home/brunopi/estado_pines.json"


# --- Constantes Modbus RTU (ajusta a tu hardware) ---
MODBUS_PORT      = '/dev/ttyUSB0'
MODBUS_BAUDRATE  = 9600
MODBUS_PARITY    = 'N'
MODBUS_COIL_PRUEBA = 5
MODBUS_TIMEOUT   = 3.0
MODBUS_RETRIES   = 1   # Reintentos internos; 0 = fallar rápido
# --- Constantes Modbus TCP (valores por defecto) ---
MODBUS_TCP_DEFAULT_PORT = 502
MODBUS_TCP_TIMEOUT      = 3.0
MODBUS_TCP_HOST    = "192.168.1.19"   # ← IP del dispositivo Modbus TCP
MODBUS_TCP_PORT    = 502                # ← Puerto TCP
MODBUS_TCP_UNIT_ID = 70                  # ← Unit ID / Slave ID fijo

# --- Diccionario de excepciones estándar Modbus ---
MODBUS_EXCEPTION_CODES = {
    0x01: "Función Ilegal (01): El esclavo no soporta el código de función.",
    0x02: "Dirección de Datos Ilegal (02): El registro o coil no existe en el esclavo.",
    0x03: "Valor de Dato Ilegal (03): El valor está fuera del rango permitido.",
    0x04: "Fallo del Dispositivo Esclavo (04): Error irrecuperable en el esclavo.",
    0x05: "Reconocimiento (05): El esclavo aceptó la petición pero tardará en procesarla.",
    0x06: "Dispositivo Esclavo Ocupado (06): El esclavo está ocupado. Reintenta más tarde.",
    0x07: "Reconocimiento Negativo (07): El esclavo no puede realizar la función.",
    0x08: "Error de Paridad de Memoria (08): Error de paridad en la memoria del esclavo.",
    0x0A: "Ruta de Gateway No Disponible (0A): El gateway no pudo conectarse al destino.",
    0x0B: "Dispositivo Destino del Gateway No Responde (0B): El destino no respondió.",
}

# ============================================================
#  CONFIGURACIÓN DE RUTAS (ajusta si es necesario)
# para que se ejecute en oro env el detector de rostros
# ============================================================
PROJECT_DIR = Path("/home/brunopi/python-proyects/zeniapi")
VENV_PYTHON = PROJECT_DIR / ".venv" / "bin" / "python"
# VENV_PYTHON = Path("/home/brunopi/python-proyects/zeniapi/.env/bin/python")
SCRIPT      = PROJECT_DIR / "contar_rostros.py"
IMAGE_PATH  = PROJECT_DIR / "nume_face.jpg"   # nombre fijo, siempre sobrescrito

# Patrón para extraer el número de rostros de la salida del script
FACE_REGEX = re.compile(r"detectó\s+(\d+)\s+rostro")

# Timeout de seguridad para el script (segundos)
SCRIPT_TIMEOUT = 60

# ============================================================
#   Fin de configuracion de variables  
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("BGRpi")
logging.getLogger("httpx").setLevel(logging.WARNING)

# ---------- Inicialización de la TFT y PWM ----------
log.info('Inicializando TFT 1.8" SPI con st7735 (Pimoroni)...')
try:
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    GPIO.setup(TFT_BL, GPIO.OUT)
    pwm = GPIO.PWM(TFT_BL, PWM_FREQ_HZ)
    pwm.start(BRILLO_INICIAL)

    disp = st7735.ST7735(
        port=0, cs=TFT_CS, dc=TFT_DC, rst=TFT_RST,
        width=TFT_W, height=TFT_H,
        rotation=0, invert=False, offset_left=0, offset_top=0,
    )
    disp.begin()

    blank = Image.new("RGB", (disp.width, disp.height), "BLACK")
    disp.display(blank)

    log.info(f"TFT lista: {disp.width}x{disp.height} | Brillo inicial: {BRILLO_INICIAL}%")
except Exception:
    log.exception("No se pudo inicializar la TFT o el PWM")
    raise

# ---------- Fuentes ----------
FONT_REG   = os.path.join(PROJECT_DIR, "Font", "Font00.ttf")
font_text  = ImageFont.truetype(FONT_REG, 13)
font_title = ImageFont.truetype(FONT_REG, 15)

# -----------Declaracion de pines GPIO ----
def guardar_estado(pines):
    estado = {str(pin): GPIO.input(pin) for pin in pines}
    with open(ESTADO_FILE, "w") as f:
        json.dump(estado, f)

def setup_pines_desde_archivo():
    estado_previo = {}
    if os.path.exists(ESTADO_FILE):
        with open(ESTADO_FILE, "r") as f:
            estado_previo = {int(k): v for k, v in json.load(f).items()}
    
    for pin in PINES_CONTROL:
        # Restaura el estado guardado, o usa LOW si es la primera vez
        nivel_inicial = estado_previo.get(pin, GPIO.LOW)
        GPIO.setup(pin, GPIO.OUT, initial=nivel_inicial)
    log.info(f"Pines declarados como salida: {PINES_CONTROL}")

    for pin in PINES_ESTADO:
        GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
    log.info(f"Pines declarados como entradas: {PINES_ESTADO}")    

# ---------- Envío de correo ----------
async def enviar_email(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("⏳ Enviando reporte por correo...")
    ok, mensaje = await asyncio.to_thread(enviar_reporte_email)
    await update.message.reply_text(mensaje)

# ---------- Error handler ----------
async def error_handler(update, context):
    log.error("Excepción en el bot:", exc_info=context.error)

# ---------- Ajuste de línea ----------
def wrap_text(text, font, max_width):
    words = text.split()
    lines, current = [], ""
    for word in words:
        candidate = (current + " " + word).strip()
        if font.getbbox(candidate)[2] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            if font.getbbox(word)[2] > max_width:
                tmp = ""
                for ch in word:
                    if font.getbbox(tmp + ch)[2] <= max_width:
                        tmp += ch
                    else:
                        lines.append(tmp)
                        tmp = ch
                current = tmp
            else:
                current = word
    if current:
        lines.append(current)
    return lines

# ---------- Pintar mensaje en la TFT ----------
def mostrar_en_tft(texto: str, titulo: str = "Telegram"):
    W, H = disp.width, disp.height
    image = Image.new("RGB", (W, H), "BLACK")
    draw  = ImageDraw.Draw(image)

    draw.rectangle((0, 0, W, 20), fill=(0, 60, 200))
    draw.text((2, 2), titulo, fill="WHITE", font=font_title)

    line_height = 16
    y = 24
    lines = wrap_text(texto, font_text, W - 4)
    for line in lines:
        if y + line_height > H:
            draw.text((2, y), "...", fill="YELLOW", font=font_text)
            break
        draw.text((2, y), line, fill="WHITE", font=font_text)
        y += line_height

    disp.display(image)

# ---------- NUEVO: Lógica Modbus profesional ----------
def _ejecutar_operacion_modbus(
    slave_id: int,
    tipo: str,
    direccion: int,
    valor: int | None = None,
) -> str:
    """
    Ejecuta una operación Modbus RTU (lectura o escritura) según el tipo.
    Devuelve siempre un string descriptivo. Nunca lanza excepción al exterior.
    """
    tipo = tipo.upper().strip()
    if tipo not in ("HR", "IR", "C", "DI"):
        return f"❌ Tipo '{tipo}' no válido. Usa: HR, IR, C o DI."

    # Validar combinaciones de escritura
    es_escritura = valor is not None
    if es_escritura and tipo in ("IR", "DI"):
        return f"❌ El tipo '{tipo}' es de solo lectura. No se puede escribir."

    client = ModbusSerialClient(
        port=MODBUS_PORT,
        baudrate=MODBUS_BAUDRATE,
        parity=MODBUS_PARITY,
        stopbits=1,
        bytesize=8,
        timeout=MODBUS_TIMEOUT,
        retries=MODBUS_RETRIES,
    )

    if not client.connect():
        return "❌ No se pudo abrir el puerto serie. Verifica conexión y permisos."

    resultado = []
    try:
        # ---------- LECTURA ----------
        if not es_escritura:
            try:
                if tipo == "HR":
                    rr = client.read_holding_registers(
                        address=direccion, count=1, slave=slave_id
                    )
                    etiqueta = f"HR[{direccion}]"
                elif tipo == "IR":
                    rr = client.read_input_registers(
                        address=direccion, count=1, slave=slave_id
                    )
                    etiqueta = f"IR[{direccion}]"
                elif tipo == "C":
                    rr = client.read_coils(
                        address=direccion, count=1, slave=slave_id
                    )
                    etiqueta = f"Coil[{direccion}]"
                else:  # DI
                    rr = client.read_discrete_inputs(
                        address=direccion, count=1, slave=slave_id
                    )
                    etiqueta = f"DI[{direccion}]"

                if rr.isError():
                    codigo = getattr(rr, "exception_code", None)
                    msg = MODBUS_EXCEPTION_CODES.get(
                        codigo, f"Código de excepción desconocido: {codigo}"
                    )
                    resultado.append(f"❌ Error Modbus en lectura de {etiqueta}: {msg}")
                else:
                    # Extraer valor según el tipo
                    if tipo in ("HR", "IR"):
                        val = rr.registers[0]
                    else:  # C o DI
                        val = rr.bits[0]
                    resultado.append(f"📖 {etiqueta} = {val}")

            except ModbusIOException as e:
                resultado.append(f"⏱️ Timeout o error de trama en lectura: {e}")
            except ConnectionException as e:
                resultado.append(f"🔌 Error de conexión durante lectura: {e}")
            except Exception as e:
                resultado.append(f"⚠️ Error inesperado en lectura: {type(e).__name__}: {e}")

        # ---------- ESCRITURA ----------
        else:
            try:
                if tipo == "HR":
                    rr = client.write_register(
                        address=direccion, value=valor, slave=slave_id
                    )
                    etiqueta = f"HR[{direccion}]"
                else:  # C
                    # Coil: 0/1 → False/True
                    bool_val = bool(valor) if valor in (0, 1) else None
                    if bool_val is None:
                        resultado.append(
                            "❌ Para Coil, el valor debe ser 0 (False) o 1 (True)."
                        )
                        return "\n".join(resultado)
                    rr = client.write_coil(
                        address=direccion, value=bool_val, slave=slave_id
                    )
                    etiqueta = f"Coil[{direccion}]"

                if rr.isError():
                    codigo = getattr(rr, "exception_code", None)
                    msg = MODBUS_EXCEPTION_CODES.get(
                        codigo, f"Código de excepción desconocido: {codigo}"
                    )
                    resultado.append(f"❌ Error Modbus en escritura de {etiqueta}: {msg}")
                else:
                    resultado.append(f"✅ {etiqueta} escrito con valor {valor}")

            except ModbusIOException as e:
                resultado.append(f"⏱️ Timeout o error de trama en escritura: {e}")
            except ConnectionException as e:
                resultado.append(f"🔌 Error de conexión durante escritura: {e}")
            except Exception as e:
                resultado.append(f"⚠️ Error inesperado en escritura: {type(e).__name__}: {e}")

    finally:
        client.close()

    return "\n".join(resultado) if resultado else "⚠️ No se obtuvo ningún resultado."

def _parse_host_port(host_str: str) -> tuple[str, int]:
    """Acepta 'host' o 'host:puerto'. Devuelve (host, puerto)."""
    if ":" in host_str:
        host, port_str = host_str.rsplit(":", 1)
        return host, int(port_str)
    return host_str, MODBUS_TCP_DEFAULT_PORT


def _ejecutar_operacion_modbus_tcp(
    host: str,
    port: int,
    unit_id: int,
    tipo: str,
    direccion: int,
    valor: int | None = None,
) -> str:
    """
    Ejecuta una operación Modbus TCP (lectura o escritura).
    Devuelve siempre un string descriptivo. Nunca lanza excepción al exterior.
    """
    tipo = tipo.upper().strip()
    if tipo not in ("HR", "IR", "C", "DI"):
        return f"? Tipo '{tipo}' no válido. Usa: HR, IR, C o DI."

    es_escritura = valor is not None
    if es_escritura and tipo in ("IR", "DI"):
        return f"? El tipo '{tipo}' es de solo lectura. No se puede escribir."

    client = ModbusTcpClient(host=host, port=port, timeout=MODBUS_TCP_TIMEOUT)

    if not client.connect():
        return f"? No se pudo conectar a {host}:{port}. Verifica red, firewall y que el esclavo esté escuchando."

    resultado = []
    try:
        # ---------- LECTURA ----------
        if not es_escritura:
            try:
                if tipo == "HR":
                    rr = client.read_holding_registers(
                        address=direccion, count=1, device_id=unit_id
                    )
                    etiqueta = f"HR[{direccion}]"
                elif tipo == "IR":
                    rr = client.read_input_registers(
                        address=direccion, count=1, device_id=unit_id
                    )
                    etiqueta = f"IR[{direccion}]"
                elif tipo == "C":
                    rr = client.read_coils(
                        address=direccion, count=1, device_id=unit_id
                    )
                    etiqueta = f"Coil[{direccion}]"
                else:  # DI
                    rr = client.read_discrete_inputs(
                        address=direccion, count=1, device_id=unit_id
                    )
                    etiqueta = f"DI[{direccion}]"

                if rr.isError():
                    codigo = getattr(rr, "exception_code", None)
                    msg = MODBUS_EXCEPTION_CODES.get(
                        codigo, f"Código de excepción desconocido: {codigo}"
                    )
                    resultado.append(
                        f"? Error Modbus en lectura de {etiqueta}: {msg}"
                    )
                else:
                    if tipo in ("HR", "IR"):
                        val = rr.registers[0]
                    else:
                        val = rr.bits[0]
                    resultado.append(
                        f"📡 TCP {host}:{port} → {etiqueta} = {val}"
                    )

            except ModbusIOException as e:
                resultado.append(f"? Timeout o error de trama en lectura TCP: {e}")
            except ConnectionException as e:
                resultado.append(f"? Error de conexión TCP durante lectura: {e}")
            except Exception as e:
                resultado.append(
                    f"? Error inesperado en lectura TCP: {type(e).__name__}: {e}"
                )

        # ---------- ESCRITURA ----------
        else:
            try:
                if tipo == "HR":
                    rr = client.write_register(
                        address=direccion, value=valor, device_id=unit_id
                    )
                    etiqueta = f"HR[{direccion}]"
                else:  # C
                    bool_val = bool(valor) if valor in (0, 1) else None
                    if bool_val is None:
                        resultado.append(
                            "? Para Coil, el valor debe ser 0 (False) o 1 (True)."
                        )
                        return "\n".join(resultado)
                    rr = client.write_coil(
                        address=direccion, value=bool_val, device_id=unit_id
                    )
                    etiqueta = f"Coil[{direccion}]"

                if rr.isError():
                    codigo = getattr(rr, "exception_code", None)
                    msg = MODBUS_EXCEPTION_CODES.get(
                        codigo, f"Código de excepción desconocido: {codigo}"
                    )
                    resultado.append(
                        f"? Error Modbus en escritura de {etiqueta}: {msg}"
                    )
                else:
                    resultado.append(
                        f"✅ TCP {host}:{port} → {etiqueta} escrito con valor {valor}"
                    )

            except ModbusIOException as e:
                resultado.append(f"? Timeout o error de trama en escritura TCP: {e}")
            except ConnectionException as e:
                resultado.append(f"? Error de conexión TCP durante escritura: {e}")
            except Exception as e:
                resultado.append(
                    f"? Error inesperado en escritura TCP: {type(e).__name__}: {e}"
                )

    finally:
        client.close()

    return "\n".join(resultado) if resultado else "?? No se obtuvo ningún resultado."

# ---------- NUEVO: Handler /modbus profesional ----------
async def modbus_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Sintaxis:
      /modbus <ID>,<TIPO>,<DIRECCION>[,<VALOR>]
    TIPOS: HR (Holding Register), IR (Input Register), C (Coil), DI (Discrete Input)
    - Sin VALOR → lectura.
    - Con VALOR → escritura (solo HR y C).
    """
    if not context.args:
        await update.message.reply_text(
            "Uso: /modbus <ID>,<TIPO>,<DIR>,<VALOR>\n"
            "Tipos: HR, IR, C, DI\n"
            "Ejemplos:\n"
            "  /modbus 70,HR,3000        (leer Holding Register 3000)\n"
            "  /modbus 70,HR,3000,1234   (escribir 1234)\n"
            "  /modbus 70,C,5,1          (escribir True en Coil 5)\n"
            "  /modbus 70,IR,100         (leer Input Register 100)"
        )
        return

    # Unir argumentos por si el usuario usa espacios tras las comas
    raw = " ".join(context.args).replace(" ", "")
    partes = raw.split(",")

    if len(partes) < 3 or len(partes) > 4:
        await update.message.reply_text(
            "❌ Formato incorrecto. Usa: /modbus <ID>,<TIPO>,<DIR>[,<VALOR>]"
        )
        return

    try:
        slave_id = int(partes[0])
        tipo = partes[1].upper().strip()
        direccion = int(partes[2])
        valor = int(partes[3]) if len(partes) == 4 else None
    except ValueError:
        await update.message.reply_text(
            "❌ ID, dirección y valor deben ser números enteros."
        )
        return

    if tipo not in ("HR", "IR", "C", "DI"):
        await update.message.reply_text(
            f"❌ Tipo '{tipo}' no válido. Usa HR, IR, C o DI."
        )
        return

    # Validación temprana de escritura en tipos de solo lectura
    if valor is not None and tipo in ("IR", "DI"):
        await update.message.reply_text(
            f"❌ El tipo '{tipo}' es de solo lectura. No se puede escribir."
        )
        return

    operacion = "escribir" if valor is not None else "leer"
    await update.message.reply_text(
        f"⏳ {operacion.capitalize()} {tipo}[{direccion}] en esclavo {slave_id}..."
    )

    resultado = await asyncio.to_thread(
        _ejecutar_operacion_modbus, slave_id, tipo, direccion, valor
    )

    await update.message.reply_text(f"📊 Resultado Modbus:\n{resultado}")
    log.info(
        f"Modbus: ID={slave_id}, TIPO={tipo}, DIR={direccion}, VALOR={valor}"
    )

async def modbus_tcp_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Sintaxis (host, puerto y unit-id están fijados en constantes):
      /modbustcp <TIPO>,<DIRECCION>[,<VALOR>]
    TIPOS: HR, IR, C, DI
    - Sin VALOR → lectura.
    - Con VALOR → escritura (solo HR y C).
    """
    if not context.args:
        await update.message.reply_text(
            f"Uso: /modbustcp <TIPO>,<DIR>[,<VALOR>]\n"
            f"Esclavo fijo: {MODBUS_TCP_HOST}:{MODBUS_TCP_PORT} (unit {MODBUS_TCP_UNIT_ID})\n"
            "Tipos: HR, IR, C, DI\n"
            "Ejemplos:\n"
            "  /modbustcp HR,3000        (leer HR 3000)\n"
            "  /modbustcp HR,3000,1234   (escribir 1234)\n"
            "  /modbustcp C,5,1          (escribir True en Coil 5)\n"
            "  /modbustcp IR,100         (leer IR 100)"
        )
        return

    raw = " ".join(context.args).replace(" ", "")
    partes = raw.split(",")

    if len(partes) < 2 or len(partes) > 3:
        await update.message.reply_text(
            "? Formato incorrecto. Usa: /modbustcp <TIPO>,<DIR>[,<VALOR>]"
        )
        return

    try:
        tipo = partes[0].upper().strip()
        direccion = int(partes[1])
        valor = int(partes[2]) if len(partes) == 3 else None
    except ValueError:
        await update.message.reply_text(
            "? La dirección y el valor deben ser números enteros."
        )
        return

    if tipo not in ("HR", "IR", "C", "DI"):
        await update.message.reply_text(
            f"? Tipo '{tipo}' no válido. Usa HR, IR, C o DI."
        )
        return

    if valor is not None and tipo in ("IR", "DI"):
        await update.message.reply_text(
            f"? El tipo '{tipo}' es de solo lectura. No se puede escribir."
        )
        return

    operacion = "escribir" if valor is not None else "leer"
    await update.message.reply_text(
        f"📡 TCP {operacion} {tipo}[{direccion}] en "
        f"{MODBUS_TCP_HOST}:{MODBUS_TCP_PORT} (unit {MODBUS_TCP_UNIT_ID})..."
    )

    resultado = await asyncio.to_thread(
        _ejecutar_operacion_modbus_tcp,
        MODBUS_TCP_HOST,
        MODBUS_TCP_PORT,
        MODBUS_TCP_UNIT_ID,
        tipo,
        direccion,
        valor,
    )

    await update.message.reply_text(f"📡 Resultado Modbus TCP:\n{resultado}")
    log.info(
        f"Modbus TCP: {MODBUS_TCP_HOST}:{MODBUS_TCP_PORT} "
        f"unit={MODBUS_TCP_UNIT_ID}, TIPO={tipo}, DIR={direccion}, VALOR={valor}"
    )

# ---------- Handlers ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "BGRpi activado.\n\n"
        "Comandos disponibles:\n"
        "/mess texto     → muestra texto en TFT\n"
        "/clear          → limpia la pantalla\n"
        "/brillo 0-100   → ajusta brillo de la TFT\n"
        "/foto           → envía última imagen\n"
        "/pines          → muestra todos los pines\n"
        "/estado         → estado de GPIO19–GPIO24\n"
        "/leer           → muestra estado de 1 pin\n"
        "/set            → activ nivel Hi/Low\n"
        "/toggle pin     → invierte estado del pin\n" 
        "/modbus         → prueba Modbus RTU\n"
        "/modbusRTU      → prueba Modbus RTU\n"
        "/email          → estado vía gmail.com\n"
        "📸 También puedes enviar una foto y se mostrará en la TFT."
    )

async def mess(update: Update, context: ContextTypes.DEFAULT_TYPE):
    texto = " ".join(context.args).strip()
    if not texto:
        await update.message.reply_text(
            "Uso: /mess tu texto aquí\nEjemplo: /mess hola mundo"
        )
        return
    try:
        mostrar_en_tft(texto)
        await update.message.reply_text(f"✅ Mostrado en TFT:\n{texto}")
    except Exception as e:
        log.exception("Error mostrando texto en TFT")
        await update.message.reply_text(f"❌ Error: {e}")

async def clear(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        blank = Image.new("RGB", (disp.width, disp.height), "BLACK")
        disp.display(blank)
        await update.message.reply_text("🧹 Pantalla limpia")
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}")

async def brillo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Uso: /brillo <0-100>\nEjemplo: /brillo 50")
        return
    try:
        valor = int(context.args[0])
        if valor < 0 or valor > 100:
            raise ValueError("Fuera de rango")
    except ValueError:
        await update.message.reply_text("❌ Valor inválido. Debe ser un número entero entre 0 y 100.")
        return

    try:
        pwm.ChangeDutyCycle(valor)
        log.info(f"Brillo ajustado a {valor}%")
        await update.message.reply_text(f"💡 Brillo ajustado a {valor}%")
    except Exception as e:
        log.exception("Error ajustando brillo")
        await update.message.reply_text(f"❌ Error al ajustar brillo: {e}")

async def estado(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        lineas = []
        for pin in PINES_ESTADO:
            val = GPIO.input(pin)
            nivel = "HIGH" if val else "LOW"
            lineas.append(f"GPIO{pin}: {nivel}")
        mensaje = "\n".join(lineas)
        await update.message.reply_text(f"📊 Estado de pines:\n{mensaje}")
        log.info("Consulta de estado de pines realizada")
    except Exception as e:
        log.exception("Error leyendo estado de pines")
        await update.message.reply_text(f"❌ Error al leer pines: {e}")

async def set_pin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        if len(context.args) != 2:
            await update.message.reply_text(
                "Uso: /set <pin> <HI|LOW>\nEjemplo: /set 17 HIGH"
            )
            return

        pin = int(context.args[0])
        nivel_str = context.args[1].upper()

        if pin not in PINES_CONTROL:
            await update.message.reply_text(
                f"❌ Pin {pin} no permitido.\nVálidos: {PINES_CONTROL}"
            )
            return

        if nivel_str not in ("HI", "LOW"):
            await update.message.reply_text("❌ Nivel inválido. Usa HIGH o LOW.")
            return

        nivel = GPIO.HIGH if nivel_str == "HI" else GPIO.LOW
        GPIO.output(pin, nivel)

        await update.message.reply_text(f"✅ GPIO{pin} → {nivel_str}")
        log.info(f"GPIO{pin} establecido en {nivel_str}")
        guardar_estado(PINES_CONTROL)

    except Exception as e:
        log.exception("Error controlando pin")
        await update.message.reply_text(f"❌ Error al controlar pin: {e}")

async def toggle_pin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        if len(context.args) != 1:
            await update.message.reply_text("Uso: /toggle <pin>\nEjemplo: /toggle 17")
            return

        pin = int(context.args[0])

        if pin not in PINES_CONTROL:
            await update.message.reply_text(
                f"❌ Pin {pin} no permitido.\nVálidos: {PINES_CONTROL}"
            )
            return

        actual = GPIO.input(pin)
        nuevo = GPIO.LOW if actual else GPIO.HIGH
        GPIO.output(pin, nuevo)
        nivel_str = "HIGH" if nuevo else "LOW"

        await update.message.reply_text(f"🔄 GPIO{pin} → {nivel_str}")
        log.info(f"GPIO{pin} invertido a {nivel_str}")
        guardar_estado(PINES_CONTROL)
        
    except Exception as e:
        log.exception("Error invirtiendo pin")
        await update.message.reply_text(f"❌ Error al invertir pin: {e}")

async def leer_pin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        if len(context.args) != 1:
            await update.message.reply_text(
                "Uso: /leer <pin>\nEjemplo: /leer 17"
            )
            return

        pin = int(context.args[0])

        # Validación: solo pines GPIO válidos en BCM (2–27, excluyendo los reservados)
        if pin not in PINES_ESTADO and pin not in PINES_CONTROL:
            await update.message.reply_text(
                f"❌ Pin {pin} no gestionado por este bot.\n"
                f"Válidos: {sorted(set(PINES_ESTADO) | set(PINES_CONTROL))}"
            )
            return

        val = GPIO.input(pin)
        nivel = "HIGH" if val else "LOW"

        await update.message.reply_text(f"📌 GPIO{pin}: {nivel}")
        log.info(f"Lectura de GPIO{pin} → {nivel}")

    except ValueError:
        await update.message.reply_text("❌ El pin debe ser un número entero.")
    except Exception as e:
        log.exception("Error leyendo pin individual")
        await update.message.reply_text(f"❌ Error al leer pin: {e}")

async def listar_pines(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        lineas = []

        # --- Pines de estado (entradas / sensores) ---
        lineas.append("📥 *Entradas (estado):*")
        if PINES_ESTADO:
            for pin in sorted(PINES_ESTADO):
                nivel = "HIGH" if GPIO.input(pin) else "LOW"
                lineas.append(f"  • GPIO{pin}: {nivel}")
        else:
            lineas.append("  (ninguno)")

        # --- Pines de control (salidas) ---
        lineas.append("")
        lineas.append("📤 *Salidas (control):*")
        if PINES_CONTROL:
            for pin in sorted(PINES_CONTROL):
                nivel = "HIGH" if GPIO.input(pin) else "LOW"
                lineas.append(f"  • GPIO{pin}: {nivel}")
        else:
            lineas.append("  (ninguno)")

        # --- Resumen ---
        total = len(set(PINES_ESTADO) | set(PINES_CONTROL))
        lineas.append("")
        lineas.append(f"🔢 Total pines gestionados: {total}")

        mensaje = "\n".join(lineas)
        await update.message.reply_text(mensaje, parse_mode="Markdown")
        log.info("Listado completo de pines consultado")

    except Exception as e:
        log.exception("Error listando pines")
        await update.message.reply_text(f"❌ Error al listar pines: {e}")

# ---------- NUEVO: Handler /modbus ----------

async def enviar_foto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ruta_foto = "/home/brunopi/python-proyects/brunopi/imagen1.jpg"
    try:
        with open(ruta_foto, "rb") as foto:
            await update.message.reply_photo(
                photo=foto,
                caption="Imagen desde la Raspberry Pi 📷"
            )
    except FileNotFoundError:
        await update.message.reply_text("❌ No se encontró el archivo de imagen.")
    except Exception as e:
        await update.message.reply_text(f"❌ Error al enviar la foto: {e}")

# ---------- NUEVO: Mostrar foto recibida en la TFT ----------
async def mostrar_foto_tft(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("🖼️ Foto recibida. Procesando para la TFT...")
    try:
        photo_file = await update.message.photo[-1].get_file()
        file_bytes = await photo_file.download_as_bytearray()
        image = Image.open(io.BytesIO(file_bytes))
        image = image.convert("RGB").resize((disp.width, disp.height))
        disp.display(image)
        await update.message.reply_text("✅ Foto mostrada en la TFT.")
        log.info("Foto de Telegram mostrada en la TFT.")
    except Exception as e:
        log.exception("Error procesando la foto de Telegram")
        await update.message.reply_text(f"❌ No se pudo mostrar la foto: {e}")



# ============================================================
#  HANDLER PRINCIPAL DE FOTOS
# ============================================================
async def handle_photo(update, context):
    # 1) Obtener la versión de mayor resolución de la foto enviada
    photo = update.message.photo[-1]
    tg_file = await context.bot.get_file(photo.file_id)

    # 2) Descargar a la SD, sobrescribiendo siempre nume_face.jpg
    try:
        await tg_file.download_to_drive(custom_path=str(IMAGE_PATH))
    except Exception as e:
        await update.message.reply_text(f"❌ No pude guardar la imagen: {e}")
        return

    # 3) Mostrar en la TFT (tu función existente)
    try:
        mostrar_en_tft(str(IMAGE_PATH))          # ← tu función actual
    except Exception as e:
        print(f"⚠️ Error al mostrar en TFT: {e}")  # no abortamos por esto

    # 4) Ejecutar el script de conteo en su propio venv
    count = await _contar_rostros_async(str(IMAGE_PATH))

    # 5) Responder al usuario
    if count is None:
        await update.message.reply_text(
            "⚠️ No se pudo analizar la imagen. Revisa los logs del servicio."
        )
    else:
        await update.message.reply_text(f"👤 Rostros detectados: {count}")


# ============================================================
#  EJECUCIÓN DEL SCRIPT EN SU VENV (sin bloquear el bot)
# ============================================================
async def _contar_rostros_async(image_path: str) -> int | None:
    """
    Ejecuta contar_rostros.py usando el intérprete de su propio venv
    y devuelve el número de rostros detectados (o None si falla).
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            str(VENV_PYTHON), str(SCRIPT), image_path,
            cwd=str(PROJECT_DIR),                    # para que encuentre el .onnx
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as e:
        print(f"❌ No se encontró el intérprete o el script: {e}")
        return None

    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(), timeout=SCRIPT_TIMEOUT
        )
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        print(f"⏱️ El script superó {SCRIPT_TIMEOUT}s y fue terminado.")
        return None

    if proc.returncode != 0:
        print(f"❌ El script falló (rc={proc.returncode}).")
        print(f"   stderr: {stderr_b.decode(errors='replace')}")
        return None

    output = stdout_b.decode(errors="replace")
    match = FACE_REGEX.search(output)
    if not match:
        print(f"❌ Salida inesperada del script:\n{output}")
        return None

    return int(match.group(1))

# ---------- Main ----------
def main():
    GPIO.setmode(GPIO.BCM)
    setup_pines_desde_archivo()

    if not BOT_TOKEN:
        log.error("Falta TELEGRAM_BOT_TOKEN en .env")
        return

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    # Handlers de comandos
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("mess", mess))
    app.add_handler(CommandHandler("clear", clear))
    app.add_handler(CommandHandler("brillo", brillo))
    app.add_handler(CommandHandler("foto", enviar_foto))
    app.add_handler(CommandHandler("pines", listar_pines))
    app.add_handler(CommandHandler("estado", estado))
    app.add_handler(CommandHandler("leer", leer_pin))
    app.add_handler(CommandHandler("set", set_pin))
    app.add_handler(CommandHandler("toggle", toggle_pin))
    app.add_handler(CommandHandler("modbus", modbus_handler))
    app.add_handler(CommandHandler("modbustcp", modbus_tcp_handler))
    app.add_handler(CommandHandler("email", enviar_email))
    

    # Handler para fotos sin comando
    app.add_handler(MessageHandler(filters.PHOTO, mostrar_foto_tft))

    app.add_error_handler(error_handler)

    log.info("Bot iniciado, esperando mensajes de Telegram...")
    try:
        app.run_polling()
    except KeyboardInterrupt:
        log.info("Detenido por el usuario")
    finally:
        try:
            pwm.stop()
            #GPIO.cleanup()
            log.info("PWM liberados correctamente")
        except Exception:
            log.exception("Error cerrando PWM/GPIO")

if __name__ == "__main__":
    main()