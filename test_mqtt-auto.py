import json
import time
import random
import paho.mqtt.client as mqtt

BROKER = "100.86.2.94"   # IP Tailscale de la Raspberry PiBROKER = "127.0.0.1"
PUERTO = 1883

# Estado inicial lógico de toda la vivienda
estado = {
    "cuarto1": {"temp": 24.5, "humedad": 55, "ac_on": 0, "setpoint": 22},
    "cuarto2": {"temp": 25.2, "humedad": 58, "ac_on": 1, "setpoint": 21},
    "servicios": {
        "calentador_on": 1,
        "temp_agua": 48.0,
        "corriente_a": 6.4,
        "potencia_w": 1472
    },
    "iluminacion": {
        "luz_escalera": 0,
        "luz_patio1": 1,
        "luz_patio2": 0,
        "luz_entrada": 0,
        "vent1": 0,
        "vent2": 1
    },
    "exterior": {
        "cortina1_pos": 100,       # 0 = Cerrada, 100 = Abierta
        "cortina2_pos": 80,
        "lluvia": 0,               # 0 = Seco, 1 = Lluviendo
        "presencia_entrada": 0,    # 0 = Despejado, 1 = Persona detectada
        "auto_modo": 1             # 1 = Automatización activa, 0 = Manual
    }
}

# Temporizador para mantener la luz de entrada encendida tras detectar presencia
temporizador_luz_entrada = 0

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print("Conectado al Broker Mosquitto. Automatización y simulación activas...")
        client.subscribe("casa/+/cmd/+", qos=1)

def on_message(client, userdata, msg):
    partes = msg.topic.split("/")
    payload = msg.payload.decode("utf-8").strip()

    if len(partes) != 4:
        return

    area = partes[1]
    dispositivo = partes[3]

    try:
        valor = int(float(payload))
    except ValueError:
        return

    if area in ["cuarto1", "cuarto2"]:
        if dispositivo == "ac":
            estado[area]["ac_on"] = 1 if valor == 1 else 0
        elif dispositivo == "setpoint":
            estado[area]["setpoint"] = max(16, min(30, valor))

    elif area == "servicios" and dispositivo == "calentador":
        estado["servicios"]["calentador_on"] = 1 if valor == 1 else 0

    elif area == "iluminacion" and dispositivo in estado["iluminacion"]:
        estado["iluminacion"][dispositivo] = 1 if valor == 1 else 0

    elif area == "exterior":
        if dispositivo == "cortina1":
            estado["exterior"]["cortina1_pos"] = max(0, min(100, valor))
        elif dispositivo == "cortina2":
            estado["exterior"]["cortina2_pos"] = max(0, min(100, valor))
        elif dispositivo == "auto_modo":
            estado["exterior"]["auto_modo"] = 1 if valor == 1 else 0

    print(f"[CMD MANUAL] {area} -> {dispositivo} = {valor}")
    publicar_todo(client)

def ejecutar_automatizaciones():
    global temporizador_luz_entrada

    if estado["exterior"]["auto_modo"] == 1:
        # REGLA 1: Si llueve, cerrar ambas cortinas completamente (0%)
        if estado["exterior"]["lluvia"] == 1:
            if estado["exterior"]["cortina1_pos"] > 0 or estado["exterior"]["cortina2_pos"] > 0:
                print("[AUTO] Lluvia detectada -> Cerrando cortinas 1 y 2 al 0%")
                estado["exterior"]["cortina1_pos"] = 0
                estado["exterior"]["cortina2_pos"] = 0

        # REGLA 2: Si el ultrasónico detecta presencia, encender luz de entrada y dar retardo de apagado
        if estado["exterior"]["presencia_entrada"] == 1:
            if estado["iluminacion"]["luz_entrada"] == 0:
                print("[AUTO] Presencia en entrada -> Encendiendo luz de puerta")
            estado["iluminacion"]["luz_entrada"] = 1
            temporizador_luz_entrada = 3  # Mantiene la luz 3 ciclos extra (6 segundos) tras irse la persona
        else:
            if temporizador_luz_entrada > 0:
                temporizador_luz_entrada -= 1
                if temporizador_luz_entrada == 0:
                    print("[AUTO] Entrada despejada -> Apagando luz de puerta")
                    estado["iluminacion"]["luz_entrada"] = 0

def actualizar_simulacion(ciclo):
    # 1. Evolución térmica de cuartos
    for c in ["cuarto1", "cuarto2"]:
        if estado[c]["ac_on"] == 1:
            if estado[c]["temp"] > estado[c]["setpoint"]:
                estado[c]["temp"] = round(estado[c]["temp"] - 0.1, 1)
        else:
            if estado[c]["temp"] < 27.5:
                estado[c]["temp"] = round(estado[c]["temp"] + 0.1, 1)

    # 2. Evolución del calentador de agua
    if estado["servicios"]["calentador_on"] == 1:
        if estado["servicios"]["temp_agua"] < 60.0:
            estado["servicios"]["temp_agua"] = round(estado["servicios"]["temp_agua"] + 0.2, 1)
    else:
        if estado["servicios"]["temp_agua"] > 24.0:
            estado["servicios"]["temp_agua"] = round(estado["servicios"]["temp_agua"] - 0.1, 1)

    # 3. Simulación de eventos exteriores (presencia y lluvia)
    estado["exterior"]["presencia_entrada"] = 1 if (ciclo % 15) in [2, 3] else 0
    estado["exterior"]["lluvia"] = 1 if (ciclo % 25) in [12, 13, 14, 15] else 0

    # 4. Aplicar reglas automáticas antes de calcular corriente y publicar
    ejecutar_automatizaciones()

    # 5. Cálculo de corriente y potencia total (230V)
    corriente = 0.8
    if estado["cuarto1"]["ac_on"]: corriente += 4.5
    if estado["cuarto2"]["ac_on"]: corriente += 4.5
    if estado["servicios"]["calentador_on"]: corriente += 6.5
    if estado["iluminacion"]["vent1"]: corriente += 0.3
    if estado["iluminacion"]["vent2"]: corriente += 0.3
    luces_activas = sum([
        estado["iluminacion"]["luz_escalera"],
        estado["iluminacion"]["luz_patio1"],
        estado["iluminacion"]["luz_patio2"],
        estado["iluminacion"]["luz_entrada"]
    ])
    corriente += luces_activas * 0.1

    corriente = round(corriente + random.uniform(-0.08, 0.08), 2)
    estado["servicios"]["corriente_a"] = max(0.0, corriente)
    estado["servicios"]["potencia_w"] = int(estado["servicios"]["corriente_a"] * 230)

def publicar_todo(client):
    for area, datos in estado.items():
        topico = f"casa/{area}/estado"
        client.publish(topico, json.dumps(datos), qos=0, retain=True)

client = mqtt.Client(client_id="simulador_vivienda_auto_rpi")
client.on_connect = on_connect
client.on_message = on_message

client.connect(BROKER, PUERTO, 60)
client.loop_start()

ciclo = 0
try:
    while True:
        actualizar_simulacion(ciclo)
        publicar_todo(client)
        ciclo += 1
        time.sleep(12)
except KeyboardInterrupt:
    print("\nSimulación detenida.")
    client.loop_stop()
    client.disconnect()

