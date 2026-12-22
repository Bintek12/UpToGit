# Raspberry Pi Bot & Control Local

Sistema de control y monitoreo local sobre Raspberry Pi con doble interfaz: **Telegram** (control remoto) y **TFT + Botones GPIO** (control local). Permite gestionar pines GPIO, mostrar información en una pantalla TFT de 1.8" (128x160, ST7735), leer/escribir registros Modbus TCP y enviar correos electrónicos con estadísticas del sistema.

---

## 📑 Tabla de Contenidos

- [Arquitectura de Software](#-arquitectura-de-software)
- [Estructura del Repositorio](#-estructura-del-repositorio)
- [Instalación y Configuración](#️-instalación-y-configuración)
- [Comandos de Telegram](#-comandos-de-telegram)
- [Captura de Pantalla de la TFT](#-captura-de-pantalla-de-la-tft)
- [Notas sobre el Funcionamiento](#-notas-sobre-el-funcionamiento)
- [Mejoras Recientes](#-mejoras-recientes)

---

## 🏗 Arquitectura de Software

El sistema se ejecuta en **dos hilos principales** para garantizar la concurrencia y el rendimiento:

| Hilo | Responsabilidad | Frecuencia |
|------|-----------------|------------|
| **Hilo Principal** (`bucle_control`) | Lee Modbus TCP, atiende botones GPIO (4 y 5), refresca la TFT con temperatura de CPU y estado del sistema. | Modbus: 1s<br>Botones: 50ms<br>TFT: 2s |
| **Hilo Secundario** (Telegram) | Procesa comandos remotos y mensajes de Telegram. Utiliza `asyncio` para no bloquear el hilo principal. | Continuo |

> ⚠️ **Nota:** Los handlers de Telegram que modifican la TFT o los GPIO deben protegerse con un lock (actualmente en desarrollo).

---

## 📂 Estructura del Repositorio

El proyecto se organiza en `/home/brunopi/python-proyects/brunopi/` y se sube a GitHub ([Bintek12/UpToGit](https://github.com/Bintek12/UpToGit)).

| Archivo | Función |
|---------|---------|
| `telegram_bot.py` | Script principal: bucle de control, handlers de Telegram, captura TFT, integración con `imagen_tft_class.py`. |
| `imagen_tft_class.py` | Clases `PantallaConFondo` y `PantallaSD` para renderizar en la TFT y capturar el frame actual como JPG. |
| `sd_card_class.py` | Clase `FatReader` para leer archivos de la tarjeta SD por SPI. |
| `enviar_correo_dinamico.py` | Script independiente para enviar estadísticas del sistema por email (ejecutado por cron y `/email`). |
| `telegram-bot.service` | Archivo de servicio `systemd` para mantener el bot ejecutándose. |
| `estado_pines.json` | Configuración de pines (entradas/salidas) cargada al inicio. |
| `esclavo_modbus.py` | Simulador o configuración del esclavo Modbus. |
| `ZmFace.py`, `contar_rostros.py`, `proximidad.py` | Módulos de visión (proyectos futuros o pruebas). |
| `radar_tracker_tft.py` | Módulo de seguimiento de radar en la TFT. |

---

## ⚙️ Instalación y Configuración

### 4.1. Hardware Requerido

- Raspberry Pi 3B+ / 4
- Pantalla TFT 1.8" SPI (ST7735S, 128x160)
- Lector de tarjetas SD SPI
- Botones en GPIO4 y GPIO5
- Módulos externos Modbus TCP (opcional)

### 4.2. Conexión de la Pantalla TFT (SPI)

| Pin de la TFT | GPIO BCM | Función |
|---------------|----------|---------|
| VCC | 3.3V / 5V | Alimentación |
| GND | GND | Tierra |
| MOSI (SDI) | GPIO 10 (Pin 19) | Datos |
| SCLK (SCK) | GPIO 11 (Pin 23) | Reloj |
| CS (CE0) | GPIO 8 (Pin 24) | Selección de Chip |
| DC (RS) | GPIO 25 (Pin 22) | Datos/Comando |
| RST (RES) | GPIO 24 (Pin 18) | Reset |
| BLK (LED) | GPIO 18 (PWM) | Retroiluminación |

### 4.3. Habilitar SPI y Preparar el Entorno

```bash
sudo raspi-config
# Interfacing Options -> SPI -> Enable
sudo reboot
```

Instalación de dependencias (en el entorno virtual):

```bash
python3 -m venv venv
source venv/bin/activate
pip install pillow pymodbus spidev RPi.GPIO python-telegram-bot
```

### 4.4. Configuración del Servicio Systemd

El archivo `telegram-bot.service` debe estar en `/etc/systemd/system/`. Ejemplo:

```ini
[Unit]
Description=Telegram Bot Brunopi
After=network.target

[Service]
Type=simple
User=brunopi
WorkingDirectory=/home/brunopi/python-proyects/brunopi
ExecStart=/home/brunopi/python-proyects/brunopi/venv/bin/python3 telegram_bot.py
Restart=always

[Install]
WantedBy=multi-user.target
```

Activar:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now telegram-bot
```

### 4.5. Tareas Programadas (Cron)

- **Diariamente a las 8:00 AM:** ejecutar `enviar_correo_dinamico.py`.
- **Mensualmente el día 1 a las 5:00 AM:** hacer respaldo de `/home/brunopi`.

```cron
0 8 * * * /usr/bin/python3 /home/brunopi/python-proyects/brunopi/enviar_correo_dinamico.py >> /home/brunopi/correo.log 2>&1
0 5 1 * * tar -czf /home/brunopi/backup_$(date +%Y%m%d).tar.gz /home/brunopi
```

---

## 🤖 Comandos de Telegram

El bot (**@BGRpi_bot**) recibe comandos con el formato `/comando parámetros`.

### Generales

| Comando | Descripción | Parámetros |
|---------|-------------|------------|
| `/start` | Muestra la ayuda con todos los comandos. | — |
| `/ping` | Responde "Pong" (prueba de vida). | — |

### TFT

| Comando | Descripción | Parámetros |
|---------|-------------|------------|
| `/mess` | Escribe un mensaje en la TFT. | Texto |
| `/clear` | Borra la pantalla. | — |
| `/brillo` | Ajusta el brillo (0-100%). | Valor |
| `/foto` | Envía la última foto almacenada. | — |
| `/captura` | Captura la pantalla actual de la TFT y la envía como JPG. | — |

### GPIO

| Comando | Descripción | Parámetros |
|---------|-------------|------------|
| `/pines` | Lista todos los pines (entrada/salida). | — |
| `/estado` | Estado de los pines de entrada. | — |
| `/set <pin> <HI/LOW>` | Fija un pin a alto/bajo. | Pin, Valor |
| `/toggle <pin>` | Invierte el estado de un pin. | Pin |
| `/leer <pin>` | Lee el estado de un pin. | Pin |

### Modbus

| Comando | Descripción | Parámetros |
|---------|-------------|------------|
| `/modbus <id> <tipo> <dir> <valor>` | Operación Modbus RTU (serial). | ID, Tipo (HR/IR/C/DI), Dirección, Valor |
| `/modbustcp <tipo> <dir> <valor>` | Operación Modbus TCP (red). | Tipo, Dirección, Valor |

### Sistema

| Comando | Descripción | Parámetros |
|---------|-------------|------------|
| `/email` | Envía un correo con estadísticas del sistema. | — |

---

## 📸 Captura de Pantalla de la TFT

La captura se realiza en el momento del renderizado:

1. La clase `PantallaConFondo` guarda el último frame en `self.ultima_imagen`.
2. El método `guardar_captura()` reconstruye el frame actual (fondo + últimos textos) y lo guarda como JPG en la carpeta `capturas_tft/`.
3. El comando `/captura` invoca este método y envía el archivo por Telegram.

---

## 📝 Notas sobre el Funcionamiento

- **Modbus TCP:** El sistema está configurado para leer el registro `HR[41]` del esclavo en `192.168.1.19:502`. Si el esclavo no responde, el sistema registra un aviso cada 30 segundos y continúa con otras tareas.
- **Logs:** Los logs se envían a la consola SSH. Para un funcionamiento sin SSH, se recomienda usar `nohup` o el servicio `systemd` (logs en `journalctl`).
- **Botones GPIO:** Los botones en GPIO4 y GPIO5 tienen *debounce* de 50 ms. Al pulsarlos, se ejecutan acciones locales (pendiente de especificar en el código).

---

## 🚀 Mejoras Recientes

- **Telegram en hilo secundario:** Se eliminó el `RuntimeError` de `set_wakeup_fd` usando `initialize()` + `start()` + `start_polling()` + `run_forever()`.
- **Rate-limit de logs Modbus:** Se limita a 1 aviso cada 30 s para no saturar.
- **Captura de TFT:** Implementada con el método `guardar_captura()` y el comando `/captura`.
- **Parada limpia:** Al pulsar `Ctrl+C`, se detiene el hilo de Telegram y se liberan PWM y GPIO correctamente.

---

## 📄 Licencia

*(Añade aquí tu licencia — por ejemplo MIT, GPL-3.0, etc.)*

## ✍️ Autor

**Brunopi** — [@BGRpi_bot](https://t.me/BGRpi_bot) · GitHub: [Bintek12](https://github.com/Bintek12)