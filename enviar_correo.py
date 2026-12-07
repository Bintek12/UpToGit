import smtplib
from email.message import EmailMessage

# --- CONFIGURACIÓN (reemplaza con tus datos) ---
EMAIL_ORIGEN = "bruno.cm8bak@gmail.com"
EMAIL_PASSWORD = "ogdr qcie jeee yuyu" # La generada en el paso anterior
EMAIL_DESTINO = "bruno.cm8bak@gmail.com"
SMTP_SERVIDOR = "smtp.gmail.com"
SMTP_PUERTO = 587

# --- CREAR EL MENSAJE ---
msg = EmailMessage()
msg["Subject"] = "Correo diario desde mi Raspberry Pi"
msg["From"] = EMAIL_ORIGEN
msg["To"] = EMAIL_DESTINO
msg.set_content("Hola, este es un correo automático enviado desde mi Raspberry Pi a las 8:00 AM.Por favor No responder.")

# --- ENVIAR EL CORREO ---
try:
    # Se conecta al servidor SMTP de Gmail y usa STARTTLS para cifrar la conexión
    with smtplib.SMTP(SMTP_SERVIDOR, SMTP_PUERTO) as server:
        server.starttls() # Inicia el cifrado TLS
        server.login(EMAIL_ORIGEN, EMAIL_PASSWORD) # Inicia sesión con la contraseña de aplicación
        server.send_message(msg) # Envía el mensaje
    print("Correo enviado exitosamente.")
except Exception as e:
    print(f"Error al enviar el correo: {e}")
