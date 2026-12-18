# ============================================================
#  radar_tracker.py  —  Seguimiento radar con HC-SR04 + L298N
# ============================================================
import RPi.GPIO as GPIO
import time
import csv
import math
from datetime import datetime

# ============================================================
#  CONFIGURACIÓN DE HARDWARE
# ============================================================
GPIO.setwarnings(False)
GPIO.setmode(GPIO.BCM)

# --- Backlight del display (tu código existente) ---
TFT_BL          = 18
PWM_FREQ_HZ     = 1000
BRILLO_INICIAL  = 50
GPIO.setup(TFT_BL, GPIO.OUT)
pwm = GPIO.PWM(TFT_BL, PWM_FREQ_HZ)
pwm.start(BRILLO_INICIAL)

# --- Sensor ultrasónico HC-SR04 ---
TRIG = 4      # salida
ECHO = 5      # entrada  (¡con divisor de tensión 5V→3.3V!)
GPIO.setup(TRIG, GPIO.OUT)
GPIO.setup(ECHO, GPIO.IN)

# --- Driver L298N para el motor paso a paso (eje PAN) ---
IN1, IN2, IN3, IN4 = 19, 20, 21, 22
for p in (IN1, IN2, IN3, IN4):
    GPIO.setup(p, GPIO.OUT)

SECUENCIA_FULL = [(1,0,0,0),(0,1,0,0),(0,0,1,0),(0,0,0,1)]
SECUENCIA_HALF = [
    (1,0,0,0),(1,1,0,0),(0,1,0,0),(0,1,1,0),
    (0,0,1,0),(0,0,1,1),(0,0,0,1),(1,0,0,1)
]
MODO_PASO = "half"   # "full" o "half" (half = más fino y suave)

if MODO_PASO == "half":
    SECUENCIA   = SECUENCIA_HALF
    MICROFACTOR = 2
else:
    SECUENCIA   = SECUENCIA_FULL
    MICROFACTOR = 1

# ============================================================
#  PARÁMETROS DEL SISTEMA (ajustar a tu montaje)
# ============================================================
STEPS_PER_REV_BASE = 200                    # motor estándar
GEAR_RATIO         = 1.0                    # 1/64 si hay reductor
STEPS_PER_REV      = STEPS_PER_REV_BASE * MICROFACTOR * GEAR_RATIO
STEPS_PER_DEG      = STEPS_PER_REV / 360.0
STEP_DELAY_S       = 0.002                  # segundos entre pasos

MAX_RANGE_CM       = 250.0                  # lectura máxima fiable
DETECTION_RANGE_CM = 200.0                  # umbral "hay objeto"
LOST_RANGE_CM      = 220.0                  # umbral "objeto perdido"

SWEEP_MIN_DEG      = -90.0                  # límite izquierdo
SWEEP_MAX_DEG      =  90.0                  # límite derecho
REST_ANGLE_DEG     =   0.0                  # ángulo de reposo

TRACK_STEP_DEG     =   3.6                  # paso de sondeo (2 pasos×1.8°)
SEARCH_STEP_DEG    =   7.2                  # paso de barrido

N_LOST             = 5                       # lecturas perdidas → SEARCH
IDLE_INTERVAL_S    = 0.3
TRACK_INTERVAL_S   = 0.03

LOG_FILE = "radar_trajectory.csv"

# ============================================================
#  ESTADO GLOBAL
# ============================================================
current_steps = 0
idx_seq       = 0
state         = "IDLE"
lost_counter  = 0
session_id    = 0
t0_session    = None

# ============================================================
#  MOTOR PASO A PASO
# ============================================================
def _write_coils(vals):
    GPIO.output(IN1, vals[0])
    GPIO.output(IN2, vals[1])
    GPIO.output(IN3, vals[2])
    GPIO.output(IN4, vals[3])

def mover_pasos(n, delay=STEP_DELAY_S):
    global idx_seq, current_steps
    if n == 0:
        return
    direction = 1 if n > 0 else -1
    for _ in range(abs(n)):
        new_steps = current_steps + direction
        deg = new_steps / STEPS_PER_DEG
        if deg < SWEEP_MIN_DEG - 0.001 or deg > SWEEP_MAX_DEG + 0.001:
            break
        idx_seq = (idx_seq + direction) % len(SECUENCIA)
        _write_coils(SECUENCIA[idx_seq])
        time.sleep(delay)
        current_steps = new_steps

def mover_a_angulo(target_deg):
    target_deg = max(SWEEP_MIN_DEG, min(SWEEP_MAX_DEG, target_deg))
    target_steps = int(round(target_deg * STEPS_PER_DEG))
    mover_pasos(target_steps - current_steps)

def posicion_grados():
    return current_steps / STEPS_PER_DEG

def soltar_motor():
    _write_coils((0, 0, 0, 0))

# ============================================================
#  SENSOR ULTRASÓNICO
# ============================================================
def medir_raw():
    """Devuelve cm, o None si no hay eco válido."""
    GPIO.output(TRIG, False)
    time.sleep(0.000002)
    GPIO.output(TRIG, True)
    time.sleep(0.00001)
    GPIO.output(TRIG, False)

    t_out = time.time() + 0.04
    while GPIO.input(ECHO) == 0:
        if time.time() > t_out:
            return None
    t_start = time.time()

    t_out = time.time() + 0.04
    while GPIO.input(ECHO) == 1:
        if time.time() > t_out:
            return None
    t_end = time.time()

    d = (t_end - t_start) * 34300 / 2.0
    if d < 2 or d > MAX_RANGE_CM:
        return None
    return d

def medir_avg(n=2):
    vals = [v for _ in range(n) if (v := medir_raw()) is not None]
    return sum(vals) / len(vals) if vals else MAX_RANGE_CM

# ============================================================
#  LOG (CSV)
# ============================================================
def init_log():
    with open(LOG_FILE, "w", newline="") as f:
        csv.writer(f).writerow([
            "session", "timestamp_iso", "t_rel_s",
            "angulo_deg", "paso_rel", "distancia_cm",
            "x_cm", "y_cm", "estado"
        ])

def nueva_sesion():
    global session_id, t0_session
    session_id += 1
    t0_session = time.time()
    print(f"--- Nueva sesión #{session_id} ---")

def log_punto(ang_deg, dist_cm, estado):
    if t0_session is None:
        return
    t_rel = time.time() - t0_session
    rad = math.radians(ang_deg)
    x = dist_cm * math.sin(rad)   # +x = derecha
    y = dist_cm * math.cos(rad)   # +y = adelante
    with open(LOG_FILE, "a", newline="") as f:
        csv.writer(f).writerow([
            session_id,
            datetime.now().isoformat(timespec="milliseconds"),
            round(t_rel, 3),
            round(ang_deg, 2),
            int(round(ang_deg * STEPS_PER_DEG)),
            round(dist_cm, 2),
            round(x, 2),
            round(y, 2),
            estado
        ])

# ============================================================
#  ESTADOS
# ============================================================
def tick_idle():
    global state, lost_counter
    d = medir_avg(1)
    if d < DETECTION_RANGE_CM:
        print(f"[IDLE→TRACK] objeto detectado a {d:.1f} cm "
              f"en {posicion_grados():.1f}°")
        nueva_sesion()
        log_punto(posicion_grados(), d, "START")
        lost_counter = 0
        state = "TRACK"
    else:
        time.sleep(IDLE_INTERVAL_S)

def tick_track():
    """Seguimiento por gradiente local de 3 puntos."""
    global state, lost_counter

    ang_center = posicion_grados()
    d_center = medir_avg(2)

    # ¿Objeto perdido?
    if d_center >= LOST_RANGE_CM:
        lost_counter += 1
        if lost_counter >= N_LOST:
            print(f"[TRACK→SEARCH] objeto perdido en {ang_center:.1f}°")
            state = "SEARCH"
        return

    # Objeto presente → registrar
    lost_counter = 0
    log_punto(ang_center, d_center, "TRACK")

    # Sondear izquierda
    mover_a_angulo(ang_center - TRACK_STEP_DEG)
    d_left = medir_avg(1)

    # Sondear derecha (2 pasos desde izquierda)
    mover_a_angulo(ang_center + TRACK_STEP_DEG)
    d_right = medir_avg(1)

    # Decidir hacia dónde apuntar
    if d_left < d_center and d_left < d_right:
        objetivo = ang_center - TRACK_STEP_DEG
    elif d_right < d_center and d_right < d_left:
        objetivo = ang_center + TRACK_STEP_DEG
    else:
        objetivo = ang_center

    mover_a_angulo(objetivo)
    soltar_motor()   # liberar bobinas entre ciclos (ahorra energía)

def tick_search():
    """Barrido completo -90° → +90° buscando el objeto."""
    global state, lost_counter

    mover_a_angulo(SWEEP_MIN_DEG)
    time.sleep(0.05)

    while True:
        ang = posicion_grados()
        d = medir_avg(1)
        if d < DETECTION_RANGE_CM:
            print(f"[SEARCH→TRACK] re-adquirido a {d:.1f} cm "
                  f"en {ang:.1f}°")
            log_punto(ang, d, "REACQ")
            lost_counter = 0
            state = "TRACK"
            return
        if ang >= SWEEP_MAX_DEG - 0.01:
            break
        mover_a_angulo(ang + SEARCH_STEP_DEG)

    print("[SEARCH→IDLE] objeto no encontrado, a reposo")
    mover_a_angulo(REST_ANGLE_DEG)
    state = "IDLE"

# ============================================================
#  BUCLE PRINCIPAL
# ============================================================
if __name__ == "__main__":
    init_log()
    mover_a_angulo(REST_ANGLE_DEG)
    time.sleep(0.3)
    soltar_motor()

    print(f"Radar listo. Posición inicial: {posicion_grados():.1f}°")
    print(f"Log: {LOG_FILE}")
    print("Ctrl+C para detener.\n")

    try:
        while True:
            if state == "IDLE":
                tick_idle()
            elif state == "TRACK":
                tick_track()
                time.sleep(TRACK_INTERVAL_S)
            elif state == "SEARCH":
                tick_search()
    except KeyboardInterrupt:
        print("\nDetenido por el usuario.")
    finally:
        soltar_motor()
        pwm.stop()
        GPIO.cleanup()