#!/usr/bin/env python3
# ============================================================
#  radar_tracker_tft.py  —  v2
#  Radar tracker con HC-SR04 + 28BYJ-48 (ULN2003) + ST7735
# ============================================================
import RPi.GPIO as GPIO
import time, csv, math, threading, logging, signal, os
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont
import st7735
from statistics import median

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
#  HARDWARE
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

# --- Sensor HC-SR04 ---
TRIG, ECHO = 13, 21
GPIO.setup(TRIG, GPIO.OUT, initial=GPIO.LOW)
GPIO.setup(ECHO, GPIO.IN)

# --- Motor 28BYJ-48 + ULN2003 ---
IN1, IN2, IN3, IN4 = 16, 19, 20, 26
for p in (IN1, IN2, IN3, IN4):
    GPIO.setup(p, GPIO.OUT)
    GPIO.output(p, GPIO.LOW)

# ============================================================
#  PARÁMETROS DEL SISTEMA
# ============================================================
#
# ============================================================
#  PARÁMETROS DEL MOTOR — PM35S (sin reductor)
# ============================================================
# PM35S: 48 pasos/rev en full-step, 7.5°/paso
# Usando SECUENCIA_HALF (8 pasos) → 96 pasos/rev efectivos
STEPS_PER_REV = 96                    # half-step efectivo
STEPS_PER_DEG = STEPS_PER_REV / 360.0 # ~0.267 pasos/grado

# Velocidad: 180° en ~5 segundos
# 180° × 0.267 = 48 pasos → 5 s / 48 = 0.104 s/paso
STEP_DELAY_MIN_S = 0.100   # crucero (~5 s por 180°)
STEP_DELAY_MAX_S = 0.150   # arranque/frenado (más lento)
RAMP_STEPS       = 10      # rampa corta (motor pequeño, poca inercia)

SECUENCIA_HALF = [
    (1,0,0,0),(1,1,0,0),(0,1,0,0),(0,1,1,0),
    (0,0,1,0),(0,0,1,1),(0,0,0,1),(1,0,0,1)
]
SECUENCIA = SECUENCIA_HALF

RAMP_STEPS       = 10      # rampa corta (motor pequeño, poca inercia)

# --- Calibración sensor ---
CM_PER_US      = 17150 / 1_000_000.0   # 0.01715 cm/µs
ECHO_TIMEOUT_S = 0.035                 # ~600 cm
MIN_CM         = 2.0
MAX_CM         = 400.0

# --- Filtro ---
_HIST_MAX = 5

# --- Rangos y barrido ---
MAX_RANGE_CM       = MAX_CM
DETECTION_RANGE_CM = 380.0
LOST_RANGE_CM      = 420.0

SWEEP_MIN_DEG   = -90.0
SWEEP_MAX_DEG   =  90.0
REST_ANGLE_DEG  =   0.0

SEARCH_STEP_DEG =   9.0

SETTLE_S        = 0.080
SCAN_PAUSE_S    = 0.040

# --- Estados ---
N_LOST           = 5
TRACK_INTERVAL_S = 0.15
IDLE_INTERVAL_S  = 0.05

LOG_FILE         = "radar_trajectory.csv"
LOG_FLUSH_EVERY  = 10
DISPLAY_INTERVAL = 0.10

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

RADAR_CX    = TFT_W // 2
RADAR_CY    = 102
RADAR_R     = 56
PANEL_TOP   = RADAR_CY + 4

# ============================================================
#  ESTADO COMPARTIDO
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
#  STOP EVENT
# ============================================================
STOP_EVENT = threading.Event()

# ============================================================
#  RENDER
# ============================================================
def render_frame(draw, img, ds):
    angle    = ds["angle"]
    distance = ds["distance"] if ds["distance"] is not None else MAX_RANGE_CM
    state    = ds["state"]
    session  = ds["session"]
    t_rel    = ds["t_rel"]
    valid    = ds["valid"]

    draw.rectangle([0, 0, TFT_W-1, TFT_H-1], fill=C_BG)

    cx, cy, r = RADAR_CX, RADAR_CY, RADAR_R
    draw.pieslice([cx-r, cy-r, cx+r, cy+r], 180, 360,
                  fill=C_FILL, outline=C_GRID)

    for pct in (0.25, 0.5, 0.75):
        rr = int(r * pct)
        draw.arc([cx-rr, cy-rr, cx+rr, cy+rr], 180, 360, fill=C_GRID)

    for ang in (-90, -45, 0, 45, 90):
        rad = math.radians(ang)
        x1 = cx + int((r-3) * math.sin(rad))
        y1 = cy - int((r-3) * math.cos(rad))
        x2 = cx + int(r * math.sin(rad))
        y2 = cy - int(r * math.cos(rad))
        draw.line([x1, y1, x2, y2], fill=C_GRID_BRIGHT)

    draw.ellipse([cx-1, cy-1, cx+1, cy+1], fill=C_ACCENT)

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

    if valid and state in ("TRACK", "SEARCH") and distance < LOST_RANGE_CM:
        scale = min(distance / DETECTION_RANGE_CM, 1.0) * r
        ox = cx + int(scale * math.sin(rad))
        oy = cy - int(scale * math.cos(rad))
        draw.ellipse([ox-5, oy-5, ox+5, oy+5], outline=C_OBJ_HALO)
        draw.ellipse([ox-2, oy-2, ox+2, oy+2], fill=C_OBJ)

    badge = STATE_COLORS.get(state, (55, 55, 55))
    draw.rectangle([0, 0, 46, 12], fill=badge)
    draw.text((3, 1), state, fill=(255, 255, 255), font=FONT_S)
    draw.text((TFT_W - 34, 1), f"S:{session}", fill=C_ACCENT, font=FONT_S)

    draw.line([0, 14, TFT_W, 14], fill=C_LINE)
    draw.text((3, 17), f"R:{int(DETECTION_RANGE_CM)}cm", fill=C_DIM, font=FONT_S)
    draw.text((TFT_W - 52, 17), f"t:{t_rel:5.1f}s", fill=C_DIM, font=FONT_S)

    draw.line([0, PANEL_TOP-2, TFT_W, PANEL_TOP-2], fill=C_LINE)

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
    while display_running and not STOP_EVENT.is_set():
        try:
            ds = display_state.snapshot()
            render_frame(draw, img, ds)
            disp.display(img)
        except Exception:
            log.exception("Error render TFT")
        time.sleep(DISPLAY_INTERVAL)
    log.info("Hilo de display finalizado.")

# ============================================================
#  MOTOR PASO A PASO  —  con rampa, clamp y STOP_EVENT
# ============================================================
current_steps = 0
idx_seq       = 0

def _write_coils(vals):
    GPIO.output(IN1, vals[0]); GPIO.output(IN2, vals[1])
    GPIO.output(IN3, vals[2]); GPIO.output(IN4, vals[3])

def _delay_for_step(step_index, total_steps):
    """Rampa triangular: lento→rápido→lento."""
    if total_steps <= 2 * RAMP_STEPS:
        return STEP_DELAY_MIN_S
    if step_index < RAMP_STEPS:
        frac = step_index / RAMP_STEPS
        return STEP_DELAY_MAX_S - (STEP_DELAY_MAX_S - STEP_DELAY_MIN_S) * frac
    if step_index > total_steps - RAMP_STEPS:
        frac = (total_steps - step_index) / RAMP_STEPS
        return STEP_DELAY_MAX_S - (STEP_DELAY_MAX_S - STEP_DELAY_MIN_S) * frac
    return STEP_DELAY_MIN_S

def mover_pasos(n):
    """Mueve n pasos con rampa; aborta si STOP_EVENT."""
    global idx_seq, current_steps
    if n == 0 or STOP_EVENT.is_set():
        return 0

    direccion = 1 if n > 0 else -1
    pasos_objetivo = abs(n)

    limite_min_pasos = int(round(SWEEP_MIN_DEG * STEPS_PER_DEG))
    limite_max_pasos = int(round(SWEEP_MAX_DEG * STEPS_PER_DEG))
    destino = current_steps + direccion * pasos_objetivo
    destino = max(limite_min_pasos, min(limite_max_pasos, destino))
    pasos_reales = abs(destino - current_steps)
    if pasos_reales == 0:
        return 0

    direccion = 1 if destino > current_steps else -1
    hechos = 0
    for i in range(pasos_reales):
        if STOP_EVENT.is_set():
            break
        idx_seq = (idx_seq + direccion) % len(SECUENCIA)
        _write_coils(SECUENCIA[idx_seq])
        time.sleep(_delay_for_step(i, pasos_reales))
        hechos += 1

    current_steps += direccion * hechos
    return hechos

def mover_a_angulo(target_deg):
    target_deg = max(SWEEP_MIN_DEG, min(SWEEP_MAX_DEG, target_deg))
    delta_pasos = int(round(target_deg * STEPS_PER_DEG)) - current_steps
    mover_pasos(delta_pasos)

def posicion_grados():
    return current_steps / STEPS_PER_DEG

def soltar_motor():
    _write_coils((0, 0, 0, 0))

def energizar_motor():
    _write_coils(SECUENCIA[idx_seq])

# ============================================================
#  SENSOR  —  busy-wait trigger, timeout separado
# ============================================================
_historial_cm = []

def _una_lectura_cm(timeout_subida_s=ECHO_TIMEOUT_S, timeout_bajada_s=ECHO_TIMEOUT_S):
    GPIO.output(TRIG, GPIO.HIGH)
    t = time.perf_counter()
    while time.perf_counter() - t < 10e-6:
        pass
    GPIO.output(TRIG, GPIO.LOW)

    t0 = time.perf_counter()
    while GPIO.input(ECHO) == 0:
        if STOP_EVENT.is_set():
            return None
        if time.perf_counter() - t0 > timeout_subida_s:
            return None

    t_start = time.perf_counter()
    while GPIO.input(ECHO) == 1:
        if STOP_EVENT.is_set():
            return None
        if time.perf_counter() - t_start > timeout_bajada_s:
            return None
    t_end = time.perf_counter()

    duracion_us = (t_end - t_start) * 1_000_000.0
    cm = duracion_us * CM_PER_US
    if cm < MIN_CM or cm > MAX_CM:
        return None
    return cm

def leer_distancia_cm(n_muestras=3, pausa_ms=60, usar_filtro_historial=False):
    global _historial_cm
    lecturas = []
    intentos = 0
    max_intentos = n_muestras * 3

    while len(lecturas) < n_muestras and intentos < max_intentos:
        if STOP_EVENT.is_set():
            break
        intentos += 1
        d = _una_lectura_cm()
        if d is not None:
            lecturas.append(d)
        time.sleep(pausa_ms / 1000.0)

    if not lecturas:
        return None

    mediana = median(lecturas)

    if usar_filtro_historial and _historial_cm:
        if abs(mediana - _historial_cm[-1]) > 15.0:
            return None

    _historial_cm.append(mediana)
    if len(_historial_cm) > _HIST_MAX:
        _historial_cm.pop(0)

    return sum(_historial_cm) / len(_historial_cm)

def reset_filtro():
    global _historial_cm
    _historial_cm = []

def medir_en_pose_actual(n_muestras=3, usar_filtro=False):
    return leer_distancia_cm(
        n_muestras=n_muestras, pausa_ms=60,
        usar_filtro_historial=usar_filtro
    )

# ============================================================
#  LOG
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
    if t0_session is None or dist_cm is None:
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
search_dir   = 1
last_target  = None

def _medir_con_pausa(n=3):
    return medir_en_pose_actual(n_muestras=n, usar_filtro=False)

def tick_idle():
    global state, lost_counter, search_dir, last_target
    ang = posicion_grados()
    d = _medir_con_pausa(n=2)
    display_state.update(
        angle=ang,
        distance=(d if d is not None else MAX_RANGE_CM),
        state="IDLE",
        valid=(d is not None),
    )

    if d is not None and d < DETECTION_RANGE_CM:
        log.info(f"[IDLE→TRACK] objeto a {d:.1f}cm en {ang:.1f}°")
        nueva_sesion()
        log_punto(ang, d, "START")
        lost_counter = 0
        last_target = (ang, d)
        display_state.update(
            session=session_id, state="TRACK", valid=True, t_rel=0.0
        )
        state = "TRACK"
        return

    siguiente = ang + search_dir * SEARCH_STEP_DEG
    if siguiente >= SWEEP_MAX_DEG:
        search_dir = -1
        siguiente = SWEEP_MAX_DEG
    elif siguiente <= SWEEP_MIN_DEG:
        search_dir = +1
        siguiente = SWEEP_MIN_DEG

    mover_a_angulo(siguiente)
    time.sleep(SETTLE_S)
    time.sleep(IDLE_INTERVAL_S)
# Variable global para dirección de seguimiento
track_dir = 0          # -1 izquierda, +1 derecha, 0 sin dirección
last_track_dist = None
TRACK_STEP_DEG = 15.0  # > cono del HC-SR04 (~15°)

def tick_track():
    global state, lost_counter, track_dir, last_track_dist
    
    ang_c = posicion_grados()
    d_c = _medir_con_pausa(n=2)
    t_rel = (time.time() - t0_session) if t0_session else 0.0
    
    # --- Objeto perdido ---
    if d_c is None or d_c >= LOST_RANGE_CM:
        lost_counter += 1
        display_state.update(angle=ang_c, distance=MAX_RANGE_CM,
                             valid=False, t_rel=t_rel)
        if lost_counter >= N_LOST:
            log.info(f"[TRACK→SEARCH] objeto perdido en {ang_c:.1f}°")
            track_dir = 0
            last_track_dist = None
            display_state.update(state="SEARCH")
            state = "SEARCH"
        return
    
    # --- Objeto presente ---
    lost_counter = 0
    log_punto(ang_c, d_c, "TRACK")
    display_state.update(angle=ang_c, distance=d_c,
                         valid=True, t_rel=t_rel)
    
    # Si la distancia cambió poco, el objeto está centrado → no mover
    if last_track_dist is not None and abs(d_c - last_track_dist) < 8.0:
        last_track_dist = d_c
        return   # ← NO mover el motor, mantener posición
    
    last_track_dist = d_c
    
    # --- El objeto se movió: decidir dirección ---
    # Sondear SOLO en la dirección actual (si hay) o en ambas si es la primera vez
    if track_dir == 0:
        # Primera vez: sondear ambos lados
        mover_a_angulo(ang_c - TRACK_STEP_DEG); time.sleep(SETTLE_S)
        d_l = _medir_con_pausa(n=2)
        mover_a_angulo(ang_c + TRACK_STEP_DEG); time.sleep(SETTLE_S)
        d_r = _medir_con_pausa(n=2)
        
        d_l_eff = d_l if d_l is not None else MAX_RANGE_CM
        d_r_eff = d_r if d_r is not None else MAX_RANGE_CM
        
        if d_l_eff < d_c and d_l_eff <= d_r_eff:
            track_dir = -1
            objetivo = ang_c - TRACK_STEP_DEG
        elif d_r_eff < d_c and d_r_eff < d_l_eff:
            track_dir = +1
            objetivo = ang_c + TRACK_STEP_DEG
        else:
            # El objeto está centrado, no mover
            mover_a_angulo(ang_c); time.sleep(SETTLE_S)
            return
    else:
        # Ya tenemos dirección: sondear SOLO en esa dirección
        # (ahorra tiempo y no pierde el objeto)
        ang_sonda = ang_c + track_dir * TRACK_STEP_DEG
        mover_a_angulo(ang_sonda); time.sleep(SETTLE_S)
        d_sonda = _medir_con_pausa(n=2)
        
        if d_sonda is not None and d_sonda < d_c:
            # El objeto está en esa dirección → seguir
            objetivo = ang_sonda
        else:
            # El objeto ya no está en esa dirección → invertir
            track_dir = -track_dir
            ang_sonda = ang_c + track_dir * TRACK_STEP_DEG
            mover_a_angulo(ang_sonda); time.sleep(SETTLE_S)
            d_sonda = _medir_con_pausa(n=2)
            if d_sonda is not None and d_sonda < d_c:
                objetivo = ang_sonda
            else:
                # No está en ningún lado → volver al centro
                objetivo = ang_c
                track_dir = 0
    
    mover_a_angulo(objetivo)
    time.sleep(SETTLE_S)
def tick_search():
    global state, lost_counter, search_dir
    ang = posicion_grados()
    d = _medir_con_pausa(n=2)
    display_state.update(
        angle=ang,
        distance=(d if d is not None else MAX_RANGE_CM),
        state="SEARCH",
        valid=(d is not None and d < LOST_RANGE_CM),
    )

    if d is not None and d < DETECTION_RANGE_CM:
        log.info(f"[SEARCH→TRACK] re-adquirido a {d:.1f}cm en {ang:.1f}°")
        log_punto(ang, d, "REACQ")
        lost_counter = 0
        display_state.update(state="TRACK", valid=True)
        state = "TRACK"
        return

    siguiente = ang + search_dir * SEARCH_STEP_DEG
    if siguiente >= SWEEP_MAX_DEG:
        search_dir = -1
        siguiente = SWEEP_MAX_DEG
    elif siguiente <= SWEEP_MIN_DEG:
        search_dir = +1
        siguiente = SWEEP_MIN_DEG

    if abs(siguiente - ang) < 1e-6:
        log.info("[SEARCH→IDLE] barrido completo sin objeto")
        mover_a_angulo(REST_ANGLE_DEG)
        time.sleep(SETTLE_S)
        display_state.update(state="IDLE", valid=False)
        state = "IDLE"
        return

    mover_a_angulo(siguiente)
    time.sleep(SETTLE_S)

# ============================================================
#  AUTOTEST
# ============================================================
def autotest_180(ciclos=1):
    pasos_180 = int(round(180.0 * STEPS_PER_DEG))
    print(f"[AUTOTEST] STEPS_PER_DEG={STEPS_PER_DEG:.4f}  pasos_180={pasos_180}")
    print(f"[AUTOTEST] t_teórico ≈ {pasos_180 * STEP_DELAY_MIN_S:.2f} s por 180° (crucero)")

    mover_a_angulo(0.0)
    time.sleep(SETTLE_S)
    soltar_motor()
    time.sleep(0.3)

    for i in range(ciclos):
        print(f"\n[AUTOTEST] --- Ciclo {i+1}/{ciclos} ---")

        t0 = time.time()
        print("[AUTOTEST] → extremo positivo...")
        mover_a_angulo(SWEEP_MAX_DEG)
        t1 = time.time()
        print(f"[AUTOTEST]    pos={posicion_grados():.1f}°  t_real={t1-t0:.2f} s")
        time.sleep(0.5)

        t0 = time.time()
        print("[AUTOTEST] ← extremo negativo...")
        mover_a_angulo(SWEEP_MIN_DEG)
        t1 = time.time()
        print(f"[AUTOTEST]    pos={posicion_grados():.1f}°  t_real={t1-t0:.2f} s")
        time.sleep(0.5)

        t0 = time.time()
        print("[AUTOTEST] → 0° (regreso)...")
        mover_a_angulo(REST_ANGLE_DEG)
        t1 = time.time()
        print(f"[AUTOTEST]    pos={posicion_grados():.1f}°  t_real={t1-t0:.2f} s")
        time.sleep(0.5)

    soltar_motor()
    print("[AUTOTEST] Fin. Motor desenergizado.")

# ============================================================
#  MAIN
# ============================================================
if __name__ == "__main__":
    init_log()
    mover_a_angulo(REST_ANGLE_DEG)
    time.sleep(SETTLE_S)
    soltar_motor()

    def _handle_signal(signum, frame):
        log.info(f"Señal {signum} recibida → deteniendo...")
        STOP_EVENT.set()

    signal.signal(signal.SIGINT,  _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    t_disp = threading.Thread(target=display_worker, daemon=True)
    t_disp.start()

    # Descomenta si quieres verificar el motor antes del barrido:
    #autotest_180(ciclos=1)

    log.info(f"Radar listo. Log: {LOG_FILE}")
    log.info("Ctrl+C o SIGTERM para detener.\n")

    try:
        while not STOP_EVENT.is_set():
            if state == "IDLE":
                tick_idle()
            elif state == "TRACK":
                tick_track()
                time.sleep(TRACK_INTERVAL_S)
            elif state == "SEARCH":
                tick_search()
    except KeyboardInterrupt:
        log.info("Detenido por el usuario (KeyboardInterrupt).")
        STOP_EVENT.set()
    except Exception:
        log.exception("Error en el bucle principal")
    finally:
        log.info("Apagando...")
        STOP_EVENT.set()
        display_running = False
        time.sleep(0.20)
        flush_log()
        soltar_motor()
        try:
            pwm.stop()
        except Exception:
            pass
        GPIO.cleanup()
        log.info("Apagado completo.")