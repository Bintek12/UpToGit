#!/usr/bin/env python3
import time
import json
import logging
import threading
import minimalmodbus
import paho.mqtt.client as mqtt

# --- LOGGING ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("puente-modbus")

# --- CONFIGURACIÓN DEL BUS RS485 COMPARTIDO ---
instrument = minimalmodbus.Instrument('/dev/ttyUSB0', 1)
instrument.serial.baudrate = 9600
instrument.serial.timeout = 0.3
instrument.close_port_after_each_call = False

bus_lock = threading.Lock()

# --- MAPA DE DISPOSITIVOS EN LA RED RS485 ---
ESCLAVOS = [
    {"id": 70, "nombre": "arduino_horno", "topic": "planta/esclavo1/telemetria", "reg_inicio": 0, "cantidad": 2},
    {"id": 20, "nombre": "controlador_temp", "topic": "planta/esclavo2/telemetria", "reg_inicio": 0, "cantidad": 3},
]

# --- CONFIGURACIÓN MQTT ---
MQTT_BROKER = "100.86.2.94"   # IP Tailscale de la Raspberry Pi
MQTT_PORT = 1883
MQTT_USER = "admin"
MQTT_PASS = "tu_password"
USE_AUTH = False              # Cambia a True si Mosquitto requiere usuario/contraseña

# --- CLIENTE MQTT ---
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

if USE_AUTH:
    client.username_pw_set(MQTT_USER, MQTT_PASS)

def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        log.info("Conectado a MQTT %s:%s", MQTT_BROKER, MQTT_PORT)
        client.subscribe("planta/+/rele")
        log.info("Suscrito a planta/+/rele")
    else:
        log.error("Fallo de conexión MQTT: %s", reason_code)

def on_disconnect(client, userdata, flags, reason_code, properties):
    log.warning("Desconectado de MQTT (reason=%s). Reintentando...", reason_code)

def on_message(client, userdata, msg):
    comando = msg.payload.decode().strip().upper()
    partes = msg.topic.split("/")

    try:
        slave_id = int(partes[1].replace("esclavo", ""))
        valor = 1 if comando == "ON" else 0

        with bus_lock:
            instrument.address = slave_id
            instrument.write_bit(0, valor, functioncode=5)

        log.info("[TX] Esclavo %s -> Coil 0 = %s", slave_id, valor)

    except Exception as e:
        log.error("[ERROR TX] No se pudo escribir en %s: %s", msg.topic, e)

client.on_connect = on_connect
client.on_disconnect = on_disconnect
client.on_message = on_message
client.reconnect_delay_set(min_delay=1, max_delay=10)

# --- CONEXIÓN INICIAL ---
try:
    client.connect(MQTT_BROKER, MQTT_PORT, 60)
except Exception as e:
    log.error("No se pudo conectar inicialmente a MQTT: %s", e)

client.loop_start()

log.info("Maestro Modbus Multi-Esclavo iniciado...")

import subprocess
import re

def obtener_temperatura_cpu():
    """Devuelve la temperatura de la CPU en °C o None."""
    try:
        salida = subprocess.check_output(['vcgencmd', 'measure_temp'], text=True)
        match = re.search(r'\d+\.\d+', salida)
        if match:
            return float(match.group())
        return None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None

def loop_modbus():
    for equipo in ESCLAVOS:
        try:
            with bus_lock:
                instrument.address = equipo["id"]
                registros = instrument.read_registers(
                    equipo["reg_inicio"],
                    equipo["cantidad"],
                    functioncode=3
                )

            datos = {
                "equipo": equipo["nombre"],
                "registros": registros
            }
            client.publish(equipo["topic"], json.dumps(datos))
            log.info("[RX] ID %s (%s): %s",
                     equipo["id"], equipo["nombre"], registros)

        except Exception as e:
            log.warning("[TIMEOUT] Sin respuesta de ID %s (%s): %s",
                        equipo["id"], equipo["nombre"], e)

        time.sleep(0.05)

def main():
    #-------- Configuracion inicial de la TFT y SD y GPIO ---------
    #Init_TFT_SD()
    #sd = SDCardSPI(bus=0, device=1)
    #fat = FatReader(sd)
    #setup_pines_desde_archivo()
    #setup_botones_gpio(pull_up=True)

    logging.getLogger("pymodbus").setLevel(logging.CRITICAL)

    #----- Cargar la imagen de fondo de la pantalla TFT -----------
    #global pantalla
    #pantalla = PantallaSD(disp, fat, "RELOJ1.JPG", ancho=128, alto=120)

    try:
        while True:
            # 1) Temperatura CPU (pruebas) y publicación MQTT
            temp = obtener_temperatura_cpu()
            if temp is not None:
                texto_temp = f"{temp:.1f}"
                log.info("Temp CPU: %s °C", texto_temp)
                client.publish("room/temp/temp1", texto_temp)
            else:
                log.warning("No se pudo leer la temperatura de la CPU")

            # 2) Una pasada de polling Modbus + publicación MQTT
            #loop_modbus()

            # 3) Pausa entre ciclos completos
            time.sleep(1.5)

    except KeyboardInterrupt:
        log.info("Detenido por usuario")
    finally:
        client.loop_stop()
        client.disconnect()
        log.info("Puente Modbus-MQTT cerrado")


if __name__ == "__main__":
    main()

