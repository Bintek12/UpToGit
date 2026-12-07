# Auotomatizacion con RaspberryPi
telegram_bot.py :  Interroga el bot de Telegram BGRpi para esperar comandos enviados
 /start    : envia todos los coamndos
 /email  : envia email a Bruno.m8bak@gmail.com
 /mess  : escribe por SPI en un TFT de 1,8pulgadas
 /clear   : Borra todo el contenido de la TFT
 /ping    : Pong
 /foto     : envia la imagen alamacanada en memoria

enviar_correo_dinamico.py : Envia un email a la dirección bruno.cm8ba@gmail.com
con datos del sistema operativo y los servicios dependientes que corren, además de la Temperatura de la CPU del RaspberryPi 
servicios importantes como el Serial, SSH, telegram.

Programado un servicio telegram-bot  para que mantenga la aplicaion telegram_bot.py ejecutándose continuamente.
