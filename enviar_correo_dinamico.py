import smtplib
import subprocess
import re
import platform
import time
from datetime import timedelta
from email.message import EmailMessage

# --- Librería para métricas del sistema ---
try:
    import psutil
except ImportError:
    psutil = None

# --- CONFIGURACIÓN (sin cambios) ---
EMAIL_ORIGEN = "bruno.cm8bak@gmail.com"
EMAIL_PASSWORD = "ogdr qcie jeee yuyu"
EMAIL_DESTINO = "bruno.cm8bak@gmail.com"
SMTP_SERVIDOR = "smtp.gmail.com"
SMTP_PUERTO = 587

SERVICIOS_A_MONITORIZAR = ["ssh", "cron", "telegram-bot", "getty@tty1", "serial-getty@ttyAMA0"]

# ---------- Funciones auxiliares existentes ----------
def obtener_temperatura_cpu():
    """Devuelve la temperatura de la CPU en °C o None."""
    try:
        salida = subprocess.check_output(['vcgencmd', 'measure_temp'], text=True)
        return float(re.search(r'\d+\.\d+', salida).group())
    except (subprocess.CalledProcessError, AttributeError, FileNotFoundError):
        return None

def obtener_estado_servicio(nombre_servicio):
    """Devuelve '✅ Activo' o '❌ Inactivo/Fallido'."""
    try:
        resultado = subprocess.run(
            ["systemctl", "is-active", "--quiet", nombre_servicio],
            capture_output=True
        )
        return "✅ Activo" if resultado.returncode == 0 else "❌ Inactivo/Fallido"
    except FileNotFoundError:
        return "⚠️ systemctl no encontrado"

# ---------- NUEVAS funciones de métricas con psutil ----------
def _formatear_bytes(bytes_val):
    """Convierte bytes a un string legible (KB, MB, GB)."""
    for unidad in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_val < 1024:
            return f"{bytes_val:.2f} {unidad}"
        bytes_val /= 1024
    return f"{bytes_val:.2f} PB"

def obtener_info_cpu():
    """Devuelve un string con el uso de CPU y la carga media."""
    if not psutil:
        return "psutil no instalado."
    try:
        # interval=None toma la diferencia desde la última llamada (rápido)
        uso = psutil.cpu_percent(interval=None)
        carga = psutil.getloadavg()  # (1min, 5min, 15min)
        nucleos = psutil.cpu_count(logical=True)
        return (
            f"🔹 Uso de CPU: {uso}%\n"
            f"   Núcleos lógicos: {nucleos}\n"
            f"   Carga media (1/5/15 min): {carga[0]:.2f} / {carga[1]:.2f} / {carga[2]:.2f}"
        )
    except Exception as e:
        return f"Error al obtener CPU: {e}"

def obtener_info_memoria():
    """Devuelve un string con la memoria RAM y Swap."""
    if not psutil:
        return "psutil no instalado."
    try:
        ram = psutil.virtual_memory()
        swap = psutil.swap_memory()
        return (
            f"🔹 Memoria RAM:\n"
            f"   Total: {_formatear_bytes(ram.total)} | Usada: {_formatear_bytes(ram.used)} ({ram.percent}%)\n"
            f"   Disponible: {_formatear_bytes(ram.available)}\n"
            f"🔹 Swap:\n"
            f"   Total: {_formatear_bytes(swap.total)} | Usada: {_formatear_bytes(swap.used)} ({swap.percent}%)"
        )
    except Exception as e:
        return f"Error al obtener memoria: {e}"

def obtener_info_disco(ruta="/"):
    """Devuelve un string con el uso del disco raíz."""
    if not psutil:
        return "psutil no instalado."
    try:
        disco = psutil.disk_usage(ruta)
        return (
            f"🔹 Disco ({ruta}):\n"
            f"   Total: {_formatear_bytes(disco.total)} | Usado: {_formatear_bytes(disco.used)} ({disco.percent}%)\n"
            f"   Libre: {_formatear_bytes(disco.free)}"
        )
    except Exception as e:
        return f"Error al obtener disco: {e}"

def obtener_info_red():
    """Devuelve un string con el tráfico de red acumulado."""
    if not psutil:
        return "psutil no instalado."
    try:
        net = psutil.net_io_counters()
        return (
            f"🔹 Red (acumulado):\n"
            f"   Enviado: {_formatear_bytes(net.bytes_sent)}\n"
            f"   Recibido: {_formatear_bytes(net.bytes_recv)}"
        )
    except Exception as e:
        return f"Error al obtener red: {e}"

def obtener_info_sistema():
    """Devuelve información básica del sistema operativo y uptime."""
    try:
        uptime_segundos = time.time() - psutil.boot_time()
        uptime_str = str(timedelta(seconds=int(uptime_segundos)))
        return (
            f"🔹 Sistema:\n"
            f"   SO: {platform.system()} {platform.release()} ({platform.machine()})\n"
            f"   Python: {platform.python_version()}\n"
            f"   Uptime: {uptime_str}"
        )
    except Exception as e:
        return f"Error al obtener sistema: {e}"

# ---------- Construcción del reporte ampliado ----------
def construir_reporte():
    """
    Construye el cuerpo del correo con todas las métricas disponibles.
    Devuelve (texto, temperatura).
    """
    temp = obtener_temperatura_cpu()
    lineas = ["Hola, este es el estado de tu Raspberry Pi.\n"]

    # --- Temperatura ---
    if temp is not None:
        lineas.append(f"🌡️ Temperatura de la CPU: {temp} °C")
    else:
        lineas.append("🌡️ Temperatura de la CPU: No disponible")

    # --- Métricas del sistema (psutil) ---
    if psutil:
        lineas.append("\n" + "="*30)
        lineas.append(obtener_info_cpu())
        lineas.append("\n" + "="*30)
        lineas.append(obtener_info_memoria())
        lineas.append("\n" + "="*30)
        lineas.append(obtener_info_disco("/"))
        lineas.append("\n" + "="*30)
        lineas.append(obtener_info_red())
        lineas.append("\n" + "="*30)
        lineas.append(obtener_info_sistema())
    else:
        lineas.append("\n⚠️ psutil no está instalado. No se pueden obtener métricas avanzadas.")

    # --- Estado de servicios ---
    lineas.append("\n" + "="*30)
    lineas.append("📊 Estado de los servicios:")
    for servicio in SERVICIOS_A_MONITORIZAR:
        lineas.append(f"  - {servicio}: {obtener_estado_servicio(servicio)}")

    return "\n".join(lineas), temp

# ---------- Envío de correo (sin cambios) ----------
def enviar_reporte_email(destino=EMAIL_DESTINO):
    """
    Envía el reporte por email.
    Retorna (ok: bool, mensaje: str).
    """
    try:
        cuerpo, _ = construir_reporte()
        msg = EmailMessage()
        msg["Subject"] = "Reporte de estado - Raspberry Pi"
        msg["From"] = EMAIL_ORIGEN
        msg["To"] = destino
        msg.set_content(cuerpo)

        with smtplib.SMTP(SMTP_SERVIDOR, SMTP_PUERTO, timeout=30) as server:
            server.starttls()
            server.login(EMAIL_ORIGEN, EMAIL_PASSWORD)
            server.send_message(msg)

        return True, f"✅ Correo enviado a {destino}"
    except Exception as e:
        return False, f"❌ Error al enviar el correo: {e}"

# ---------- Ejecución manual ----------
if __name__ == "__main__":
    ok, mensaje = enviar_reporte_email()
    print(mensaje)