#!/usr/bin/env python3
import subprocess
import re
import time
import json
import random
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

def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        log.info("Conectado a MQTT %s:%s", MQTT_BROKER, MQTT_PORT)
        # Suscripción a todos los pubTopic configurados en tus switches y sliders
        topics_control = [
            "casa/calentador/set",
            "casa/luces/escalera/set",
            "casa/luces/patios/set",
            "casa/cortina/set",
            "casa/ventilador/set",
            "casa/motores/auxiliar/set",
            "casa/logica/auto/set",
            "planta/esclavo1/set",
            "planta/esclavo2/set"
        ]
        for t in topics_control:
            client.subscribe(t)
        log.info("Suscrito a %d topics: %s", len(topics_control), topics_control)
    else:
        log.error("Fallo de conexión MQTT: %s", reason_code)

def on_disconnect(client, userdata, flags, reason_code, properties):
    log.warning("Desconectado de MQTT (reason=%s). Reintentando...", reason_code)

def on_message(client, userdata, msg):
    topic = msg.topic
    payload = msg.payload.decode("utf-8").strip()
    log.info(f"Comando recibido -> {topic}: {payload}")

    # ---- Rama A: comandos de la app (widgets) ----
    if topic.startswith("casa/"):
        if topic == "casa/calentador/set":
            estado["calentador"] = payload
            client.publish("casa/calentador/estado", estado["calentador"], retain=True)
            # Acción física por GPIO
            if payload.upper() == "ON":
                #GPIO.output(PIN_CALENTADOR, GPIO.HIGH)
                log.info("#GPIO.output(PIN_CALENTADOR, GPIO.HIGH)")
            else:
                #GPIO.output(PIN_CALENTADOR, GPIO.LOW)
                log.info("#GPIO.output(PIN_CALENTADOR, GPIO.LOW)")
        elif topic == "casa/luces/escalera/set":
            estado["luz_escalera"] = payload
            client.publish("casa/luces/escalera/estado", estado["luz_escalera"], retain=True)
        # ... resto de topics casa/...

    # ---- Rama B: comandos hacia esclavos Modbus ----
    elif topic.startswith("planta/esclavo") and topic.endswith("/set"):
        comando = payload.upper()
        partes = topic.split("/")
        esclavo_topic = partes[1]  # "esclavo1"

        esclavo = next(
            (e for e in ESCLAVOS if e["topic"].startswith(f"planta/{esclavo_topic}/")),
            None
        )
        if esclavo is None:
            log.error("Esclavo no encontrado para %s", topic)
            return

        slave_id = esclavo["id"]  # 70 o 20, el real
        valor = 1 if comando == "ON" else 0
        try:
            with bus_lock:
                instrument.address = slave_id
                instrument.write_bit(0, valor, functioncode=5)
            log.info("[TX] %s (id=%s) -> Coil 0 = %s", esclavo["nombre"], slave_id, valor)
        except Exception as e:
            log.error("[ERROR TX] %s: %s", topic, e)

    else:
        log.debug("Topic no manejado: %s", topic)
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

# Estado inicial sincronizado con tus widgets de IoT MQTT Panel
estado = {
    "temp1": 24.0,
    "temp_cuarto": 23.5,
    "humedad_cuarto": 55,
    "temp_calentador": 48.0,
    "calentador": "OFF",      # ON / OFF
    "corriente": 1.25,
    "luz_escalera": "OFF",    # ON / OFF
    "luces_patios": "OFF",    # ON / OFF
    "cortina": 0,             # 0 - 100
    "ventilador": 0,          # 0 - 100
    "motor_auxiliar": "OFF",  # ON / OFF
    "modo_auto": "ON",        # ON / OFF
    "lluvia": "NO",
    "presencia": "DESPEJADO",
    "nivel_tanque": 115.0
}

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

def publicar_todo(client):
    # Publicación de sensores (valores individuales sin JSON)
    client.publish("room/temp/temp1", f"{estado['temp1']:.1f}")
    client.publish("casa/clima/temperatura", f"{estado['temp_cuarto']:.1f}")
    client.publish("casa/clima/humedad", str(estado["humedad_cuarto"]))
    client.publish("casa/calentador/temperatura", f"{estado['temp_calentador']:.1f}")
    client.publish("casa/energia/corriente", f"{estado['corriente']:.2f}")
    client.publish("casa/sensores/lluvia", estado["lluvia"])
    client.publish("casa/sensores/presencia", estado["presencia"])
    client.publish("casa/sensores/ultrasonico", f"{estado['nivel_tanque']:.1f}")

    # Publicación de estados de actuadores (retained para sincronizar al abrir la app)
    client.publish("casa/calentador/estado", estado["calentador"], retain=True)
    client.publish("casa/luces/escalera/estado", estado["luz_escalera"], retain=True)
    client.publish("casa/luces/patios/estado", estado["luces_patios"], retain=True)
    client.publish("casa/cortina/posicion", str(estado["cortina"]), retain=True)
    client.publish("casa/ventilador/velocidad", str(estado["ventilador"]), retain=True)
    client.publish("casa/motores/auxiliar/estado", estado["motor_auxiliar"], retain=True)
    client.publish("casa/logica/auto/estado", estado["modo_auto"], retain=True)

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

def actualizar(client):
    # Simulación suave de variación de sensores
    estado["temp_cuarto"] = round(max(18.0, min(32.0, estado["temp_cuarto"] + random.uniform(-0.2, 0.2))), 1)
    estado["humedad_cuarto"] = max(35, min(80, estado["humedad_cuarto"] + random.choice([-1, 0, 1])))

    # Si el calentador está encendido, sube la temperatura del agua y el consumo
    if estado["calentador"] == "ON":
        estado["temp_calentador"] = round(min(75.0, estado["temp_calentador"] + 0.4), 1)
        base_corriente = 11.5
    else:
        estado["temp_calentador"] = round(max(25.0, estado["temp_calentador"] - 0.1), 1)
        base_corriente = 1.2

    # Ajuste de corriente según ventilador y luces
    extra_corriente = (estado["ventilador"] / 100.0) * 0.6
    if estado["luz_escalera"] == "ON":
        extra_corriente += 0.15
    if estado["luces_patios"] == "ON":
        extra_corriente += 0.45

    estado["corriente"] = round(base_corriente + extra_corriente + random.uniform(-0.05, 0.05), 2)
    estado["nivel_tanque"] = round(max(20.0, min(150.0, estado["nivel_tanque"] + random.uniform(-0.3, 0.3))), 1)

# --- CLIENTE MQTT ---
client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
if USE_AUTH:
    client.username_pw_set(MQTT_USER, MQTT_PASS)
client.on_connect = on_connect
client.on_disconnect = on_disconnect
client.on_message = on_message
client.reconnect_delay_set(min_delay=1, max_delay=10)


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
                estado["temp1"] = temp
            else:
                log.warning("No se pudo leer la temperatura de la CPU")

            publicar_todo(client)
            actualizar(client)

            # 2) Una pasada de polling Modbus + publicación MQTT
            #loop_modbus()

            # 3) Pausa entre ciclos completos
            time.sleep(10)

    except KeyboardInterrupt:
        log.info("Detenido por usuario")
    finally:
        client.loop_stop()
        client.disconnect()
        log.info("Puente Modbus-MQTT cerrado")



# --- CONEXIÓN INICIAL ---
try:
    client.connect(MQTT_BROKER, MQTT_PORT, 60)
except Exception as e:
    log.error("No se pudo conectar inicialmente a MQTT: %s", e)

client.loop_start()

log.info("Maestro Modbus Multi-Esclavo iniciado...")


if __name__ == "__main__":
    main()

