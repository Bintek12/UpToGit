#!/usr/bin/env python3
# ============================================================
#  radar_tracker_tft.py
#  Radar tracker con HC-SR04 + L298N + ST7735 (128x160)
# ============================================================
import RPi.GPIO as GPIO
import time, csv, math, threading, logging
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont
import st7735

# ============================================================
#  LOGGING
# ============================================================
log = logging.getLogger("radar")
log.setLevel(logging.INFO)
if not log.handlers:
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    log.addHandler(h)

# ============================================================
#  CONFIGURACIÓN DE HARDWARE
# ============================================================
GPIO.setwarnings(False)
GPIO.setmode(GPIO.BCM)

# --- TFT ST7735 ---
TFT_DC, TFT_RST, TFT_BL, TFT_CS = 25, 27, 18, 0
TFT_W, TFT_H = 128, 160
PWM_FREQ_HZ     = 1000
BRILLO_INICIAL  = 60

GPIO.setup(TFT_BL, GPIO.OUT)
pwm = GPIO.PWM(TFT_BL, PWM_FREQ_HZ)
pwm.start(BRILLO_INICIAL)

# --- Sensor ultrasónico HC-SR04 ---
TRIG, ECHO = 13, 21       # ECHO con divisor 5V→3.3V (1kΩ + 2kΩ)
GPIO.setup(TRIG, GPIO.OUT)
GPIO.setup(ECHO, GPIO.IN)

# --- Motor paso a paso (eje PAN) ---
IN1, IN2, IN3, IN4 = 16, 19, 20, 26
for p in (IN1, IN2, IN3, IN4):
    GPIO.setup(p, GPIO.OUT)

# ============================================================
#  PARÁMETROS DEL SISTEMA
# ============================================================
STEPS_PER_REV_BASE = 200
GEAR_RATIO         = 1.0
SECUENCIA_HALF = [
    (1,0,0,0),(1,1,0,0),(0,1,0,0),(0,1,1,0),
    (0,0,1,0),(0,0,1,1),(0,0,0,1),(1,0,0,1)
]
SECUENCIA   = SECUENCIA_HALF
MICROFACTOR = 2
STEPS_PER_REV = STEPS_PER_REV_BASE * MICROFACTOR * GEAR_RATIO  # 400
STEPS_PER_DEG = STEPS_PER_REV / 360.0                          # ~1.111
STEP_DELAY_S  = 0.002

MAX_RANGE_CM       = 250.0
DETECTION_RANGE_CM = 200.0
LOST_RANGE_CM      = 220.0

SWEEP_MIN_DEG   = -90.0
SWEEP_MAX_DEG   =  90.0
REST_ANGLE_DEG  =   0.0
TRACK_STEP_DEG  =   3.6
SEARCH_STEP_DEG =   7.2

N_LOST          = 5
IDLE_INTERVAL_S = 0.3
TRACK_INTERVAL_S = 0.03

LOG_FILE         = "radar_trajectory.csv"
LOG_FLUSH_EVERY  = 10
DISPLAY_INTERVAL = 0.10   # 10 fps

# ============================================================
#  DISPLAY — inicialización
# ============================================================
try:
    disp = st7735.ST7735(
        port=0, cs=TFT_CS, dc=TFT_DC, rst=TFT_RST,
        width=TFT_W, height=TFT_H,
        rotation=0, invert=False, offset_left=0, offset_top=0,
    )
    disp.begin()
    disp.display(Image.new("RGB", (disp.width, disp.height), "BLACK"))
    log.info(f"TFT lista: {disp.width}x{disp.height} | Brillo: {BRILLO_INICIAL}%")
except Exception:
    log.exception("No se pudo inicializar la TFT")
    raise

# Fuentes
try:
    FONT_S = ImageFont.truetype(
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 9)
    FONT_M = ImageFont.truetype(
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 10)
except Exception:
    FONT_S = FONT_M = ImageFont.load_default()

# Paleta
C_BG          = (0, 0, 0)
C_GRID        = (0, 55, 0)
C_GRID_BRIGHT = (0, 110, 0)
C_FILL        = (0, 14, 0)
C_LINE        = (0, 70, 0)
C_TEXT        = (220, 220, 220)
C_DIM         = (140, 140, 140)
C_ACCENT      = (0, 200, 255)
C_BEAM        = (0, 255, 80)
C_BEAM_IDLE   = (90, 90, 90)
C_BEAM_SEARCH = (255, 200, 0)
C_OBJ         = (255, 60, 60)
C_OBJ_HALO    = (255, 140, 140)

STATE_COLORS = {
    "IDLE":   (55, 55, 55),
    "TRACK":  (0, 160, 0),
    "SEARCH": (180, 120, 0),
}

# Geometría del radar (portrait)
RADAR_CX    = TFT_W // 2       # 64
RADAR_CY    = 102              # centro del semicírculo
RADAR_R     = 56
PANEL_TOP   = RADAR_CY + 4     # 106

# ============================================================
#  ESTADO COMPARTIDO ENTRE HILOS
# ============================================================
class DisplayState:
    def __init__(self):
        self.lock = threading.Lock()
        self.data = {
            "angle": 0.0,
            "distance": MAX_RANGE_CM,
            "state": "IDLE",
            "session": 0,
            "t_rel": 0.0,
            "valid": False,
        }
    def update(self, **kw):
        with self.lock:
            self.data.update(kw)
    def snapshot(self):
        with self.lock:
            return dict(self.data)

display_state = DisplayState()
display_running = True

# ============================================================
#  RENDER
# ============================================================
def render_frame(draw, img, ds):
    angle    = ds["angle"]
    distance = ds["distance"]
    state    = ds["state"]
    session  = ds["session"]
    t_rel    = ds["t_rel"]
    valid    = ds["valid"]

    # 1) Fondo
    draw.rectangle([0, 0, TFT_W-1, TFT_H-1], fill=C_BG)

    # 2) Semicírculo radar
    cx, cy, r = RADAR_CX, RADAR_CY, RADAR_R
    draw.pieslice([cx-r, cy-r, cx+r, cy+r], 180, 360,
                  fill=C_FILL, outline=C_GRID)

    # 3) Anillos de rango 25/50/75 %
    for pct in (0.25, 0.5, 0.75):
        rr = int(r * pct)
        draw.arc([cx-rr, cy-rr, cx+rr, cy+rr], 180, 360, fill=C_GRID)

    # 4) Ticks angulares cada 45°
    for ang in (-90, -45, 0, 45, 90):
        rad = math.radians(ang)
        x1 = cx + int((r-3) * math.sin(rad))
        y1 = cy - int((r-3) * math.cos(rad))
        x2 = cx + int(r * math.sin(rad))
        y2 = cy - int(r * math.cos(rad))
        draw.line([x1, y1, x2, y2], fill=C_GRID_BRIGHT)

    # Origen
    draw.ellipse([cx-1, cy-1, cx+1, cy+1], fill=C_ACCENT)

    # 5) Beam actual
    if state == "TRACK":
        beam_c = C_BEAM
    elif state == "SEARCH":
        beam_c = C_BEAM_SEARCH
    else:
        beam_c = C_BEAM_IDLE
    rad = math.radians(angle)
    bx = cx + int(r * math.sin(rad))
    by = cy - int(r * math.cos(rad))
    draw.line([cx, cy, bx, by], fill=beam_c)

    # 6) Blip del objeto
    if valid and state in ("TRACK", "SEARCH") and distance < LOST_RANGE_CM:
        scale = min(distance / DETECTION_RANGE_CM, 1.0) * r
        ox = cx + int(scale * math.sin(rad))
        oy = cy - int(scale * math.cos(rad))
        draw.ellipse([ox-5, oy-5, ox+5, oy+5], outline=C_OBJ_HALO)
        draw.ellipse([ox-2, oy-2, ox+2, oy+2], fill=C_OBJ)

    # 7) Barra superior: estado + sesión
    badge = STATE_COLORS.get(state, (55, 55, 55))
    draw.rectangle([0, 0, 46, 12], fill=badge)
    draw.text((3, 1), state, fill=(255, 255, 255), font=FONT_S)
    draw.text((TFT_W - 34, 1), f"S:{session}", fill=C_ACCENT, font=FONT_S)

    # 8) Sub-barra: rango y tiempo
    draw.line([0, 14, TFT_W, 14], fill=C_LINE)
    draw.text((3, 17), f"R:{int(DETECTION_RANGE_CM)}cm", fill=C_DIM, font=FONT_S)
    draw.text((TFT_W - 52, 17), f"t:{t_rel:5.1f}s", fill=C_DIM, font=FONT_S)

    # 9) Separador inferior
    draw.line([0, PANEL_TOP-2, TFT_W, PANEL_TOP-2], fill=C_LINE)

    # 10) Panel inferior (4 líneas)
    x_cm = distance * math.sin(rad)
    y_cm = distance * math.cos(rad)
    pas  = int(round(angle * STEPS_PER_DEG))
    y = PANEL_TOP
    draw.text((3, y), f"ANG {angle:+6.1f}", fill=C_TEXT, font=FONT_S)
    draw.text((TFT_W-56, y), f"d {distance:5.1f}cm", fill=C_TEXT, font=FONT_S)
    y += 11
    draw.text((3, y), f"X {x_cm:+6.1f}cm", fill=C_TEXT, font=FONT_S)
    draw.text((TFT_W-56, y), f"Y {y_cm:5.1f}cm", fill=C_TEXT, font=FONT_S)
    y += 11
    draw.text((3, y), f"PAS {pas:+5d}", fill=C_TEXT, font=FONT_S)
    ok_col = C_BEAM if valid else C_DIM
    draw.text((TFT_W-20, y), "OK" if valid else "--", fill=ok_col, font=FONT_S)


def display_worker():
    global display_running
    img  = Image.new("RGB", (TFT_W, TFT_H), C_BG)
    draw = ImageDraw.Draw(img)
    log.info("Hilo de display iniciado.")
    while display_running:
        try:
            ds = display_state.snapshot()
            render_frame(draw, img, ds)
            disp.display(img)
        except Exception:
            log.exception("Error render TFT")
        time.sleep(DISPLAY_INTERVAL)
    log.info("Hilo de display finalizado.")

# ============================================================
#  MOTOR PASO A PASO
# ============================================================
current_steps = 0
idx_seq       = 0

def _write_coils(vals):
    GPIO.output(IN1, vals[0]); GPIO.output(IN2, vals[1])
    GPIO.output(IN3, vals[2]); GPIO.output(IN4, vals[3])

def mover_pasos(n, delay=STEP_DELAY_S):
    global idx_seq, current_steps
    if n == 0:
        return
    d = 1 if n > 0 else -1
    for _ in range(abs(n)):
        new_steps = current_steps + d
        deg = new_steps / STEPS_PER_DEG
        if deg < SWEEP_MIN_DEG - 0.001 or deg > SWEEP_MAX_DEG + 0.001:
            break
        idx_seq = (idx_seq + d) % len(SECUENCIA)
        _write_coils(SECUENCIA[idx_seq])
        time.sleep(delay)
        current_steps = new_steps

def mover_a_angulo(target_deg):
    target_deg = max(SWEEP_MIN_DEG, min(SWEEP_MAX_DEG, target_deg))
    mover_pasos(int(round(target_deg * STEPS_PER_DEG)) - current_steps)

def posicion_grados():
    return current_steps / STEPS_PER_DEG

def soltar_motor():
    _write_coils((0, 0, 0, 0))

# ============================================================
#  SENSOR (con time.perf_counter + mediana para robustez)
# ============================================================
def medir_raw():
    GPIO.output(TRIG, False)
    time.sleep(0.000002)
    GPIO.output(TRIG, True)
    time.sleep(0.00001)
    GPIO.output(TRIG, False)

    t_out = time.perf_counter() + 0.04
    while GPIO.input(ECHO) == 0:
        if time.perf_counter() > t_out:
            return None
    t0 = time.perf_counter()

    t_out = time.perf_counter() + 0.04
    while GPIO.input(ECHO) == 1:
        if time.perf_counter() > t_out:
            return None
    t1 = time.perf_counter()

    d = (t1 - t0) * 34300 / 2.0
    if d < 2 or d > MAX_RANGE_CM:
        return None
    return d

def medir_avg(n=3):
    vals = [v for _ in range(n) if (v := medir_raw()) is not None]
    if not vals:
        return MAX_RANGE_CM
    vals.sort()
    return vals[len(vals)//2]     # mediana (robusta a outliers)

# ============================================================
#  LOG (con buffer por rendimiento)
# ============================================================
session_id    = 0
t0_session    = None
log_buffer    = []

def init_log():
    with open(LOG_FILE, "w", newline="") as f:
        csv.writer(f).writerow([
            "session", "timestamp_iso", "t_rel_s",
            "angulo_deg", "paso_rel", "distancia_cm",
            "x_cm", "y_cm", "estado"
        ])

def flush_log():
    global log_buffer
    if not log_buffer:
        return
    with open(LOG_FILE, "a", newline="") as f:
        csv.writer(f).writerows(log_buffer)
    log_buffer = []

def nueva_sesion():
    global session_id, t0_session
    session_id += 1
    t0_session = time.time()
    log.info(f"--- Nueva sesión #{session_id} ---")

def log_punto(ang_deg, dist_cm, estado):
    global log_buffer
    if t0_session is None:
        return
    t_rel = time.time() - t0_session
    rad = math.radians(ang_deg)
    x = dist_cm * math.sin(rad)
    y = dist_cm * math.cos(rad)
    log_buffer.append([
        session_id,
        datetime.now().isoformat(timespec="milliseconds"),
        round(t_rel, 3),
        round(ang_deg, 2),
        int(round(ang_deg * STEPS_PER_DEG)),
        round(dist_cm, 2),
        round(x, 2),
        round(y, 2),
        estado,
    ])
    if len(log_buffer) >= LOG_FLUSH_EVERY:
        flush_log()

# ============================================================
#  MÁQUINA DE ESTADOS
# ============================================================
state        = "IDLE"
lost_counter = 0

def tick_idle():
    global state, lost_counter
    d = medir_avg(1)
    ang = posicion_grados()
    display_state.update(angle=ang, distance=d, state="IDLE", valid=False)
    if d < DETECTION_RANGE_CM:
        log.info(f"[IDLE→TRACK] objeto a {d:.1f}cm en {ang:.1f}°")
        nueva_sesion()
        log_punto(ang, d, "START")
        lost_counter = 0
        display_state.update(session=session_id, state="TRACK",
                             valid=True, t_rel=0.0)
        state = "TRACK"
    else:
        time.sleep(IDLE_INTERVAL_S)


def tick_track():
    global state, lost_counter

    ang_c = posicion_grados()
    d_c   = medir_avg(2)
    t_rel = (time.time() - t0_session) if t0_session else 0.0

    # ¿Objeto perdido?
    if d_c >= LOST_RANGE_CM:
        lost_counter += 1
        display_state.update(angle=ang_c, distance=d_c,
                             valid=False, t_rel=t_rel)
        if lost_counter >= N_LOST:
            log.info(f"[TRACK→SEARCH] objeto perdido en {ang_c:.1f}°")
            display_state.update(state="SEARCH")
            state = "SEARCH"
        return

    # Objeto presente
    lost_counter = 0
    log_punto(ang_c, d_c, "TRACK")
    display_state.update(angle=ang_c, distance=d_c,
                         valid=True, t_rel=t_rel)

    # Sondear izquierda / centro / derecha (gradiente local)
    mover_a_angulo(ang_c - TRACK_STEP_DEG)
    d_l = medir_avg(1)
    mover_a_angulo(ang_c + TRACK_STEP_DEG)
    d_r = medir_avg(1)

    if d_l < d_c and d_l < d_r:
        objetivo = ang_c - TRACK_STEP_DEG
    elif d_r < d_c and d_r < d_l:
        objetivo = ang_c + TRACK_STEP_DEG
    else:
        objetivo = ang_c

    mover_a_angulo(objetivo)
    soltar_motor()   # quitar si el sensor "cae" por gravedad


def tick_search():
    global state, lost_counter

    mover_a_angulo(SWEEP_MIN_DEG)
    time.sleep(0.05)

    while True:
        ang = posicion_grados()
        d   = medir_avg(1)
        display_state.update(angle=ang, distance=d,
                             state="SEARCH", valid=(d < LOST_RANGE_CM))
        if d < DETECTION_RANGE_CM:
            log.info(f"[SEARCH→TRACK] re-adquirido a {d:.1f}cm en {ang:.1f}°")
            log_punto(ang, d, "REACQ")
            lost_counter = 0
            display_state.update(state="TRACK", valid=True)
            state = "TRACK"
            return
        if ang >= SWEEP_MAX_DEG - 0.01:
            break
        mover_a_angulo(ang + SEARCH_STEP_DEG)

    log.info("[SEARCH→IDLE] objeto no encontrado, a reposo")
    mover_a_angulo(REST_ANGLE_DEG)
    display_state.update(state="IDLE", valid=False)
    state = "IDLE"

# ============================================================
#  MAIN
# ============================================================
if __name__ == "__main__":
    init_log()
    mover_a_angulo(REST_ANGLE_DEG)
    time.sleep(0.3)
    soltar_motor()

    # Arrancar hilo de display
    t_disp = threading.Thread(target=display_worker, daemon=True)
    t_disp.start()

    log.info(f"Radar listo. Log: {LOG_FILE}")
    log.info("Ctrl+C para detener.\n")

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
        log.info("Detenido por el usuario.")
    finally:
        display_running = False
        time.sleep(0.15)            # dejar terminar el render en curso
        flush_log()
        soltar_motor()
        pwm.stop()
        GPIO.cleanup()
        log.info("Apagado completo.")