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


---

Que hice con la RaspberryPi:  


Crear un servicio para que se ejecute siempre llamado telegram-bot 
El servicio ejecuta un script de Python llamado telegram_bot.py este scrip toma de la API de telegram cada último mensaje que llegan, los procesa para extraer los comandos y ejecuta las acciones definidas en los comandos.


Los comandos son destinados para que la RaspberryPi maneje sus pines de entrada/salida y realice comunicación con otros sistemas.
 Desde el boot de Telegram el comando /start envía todas las acciones posibles para facilitar la comprensión de cada comando.
De esta manera es posible integrar Software y Hardware.  


La raspberryPi tine acopladoa los pines GPIO correspondientes, el harware de una pantalla TFT de 1,8pulgadas, en ella se puede escribir un mensaje enviado por el bot de Telegram con el comando /mess Hola este es un mensaje de texto largo. También puedes tomar una foto y enviarla por telegram, sin comando ninguno la RaspberryPi detecta el formato quellega y combierte la imagen al formato adecuado y al tamaño correcto para la TFT de 1,8pulgadas y 256 colores.   


Comando /imagen, el RaspberryPi envía una foto previamente alamcenada en la SD apra el bot de Telegram.  


La patalla además decibe conado para modificar el brillo de la pantalla /brillo 100  sube el brillo al máximo, para ello se utiliza en el control de la iluminación el ping GPIO18, pin físico el 12 que actua como un modulador de ancho de pulso, lo que reslta una variación promedio del voltaje en ese pin. Y un ultimo comando /clear para dejar limpia la pantalla.  


Existe otro comando importante y es para solicitarle que envie un email a l buzon de bruno.cm8bak@gmail.com con datos estadísticos de memoria, carga de CPU, estado de la /email, para ello se ejecuta el Scrip en Python enviar_correo_dinamico.py se programo independiente, pues en el cron del sistema operativo se ejecuta una tarea diaria a las 8 am de enviar el estado del RaspberryP. 


 
El resto de los comandos están destinados un grupo a la interracion con el Harwar mediante interrogación directa de los pines como  
/pines                      retorna estado de todos los pines Entrada/Salida  
/estado                    retorna el estado de los pines de entrada  
/set (pin),(Hi/Low)   fija el valor de un pin a Hi/Low  
/togle (pin)              Invierte el estado del pin  
/leer (pin)                retorna el estado de un pin  


Y el otro grupo a la comunicación con otros Hardware por protocolo Modbus RTU via serial RS232 o RS482 y por protocolo Modbus TCP via red IP  
/modbus  (ID),(TIPO),(DIR),(VALOR)  
/modbusTCP (TIPO),(DIR),(VALOR)  


El ultimo comando menos importante es 


/ping    retorna pong  
Pero no es necesario, las respuestas de los otros comandos indican que el RaspberryPi esta activo, funcionando e interactuando el servicio.


Para que todo esto funcionara fue necesario instalar las librerías necesarias, además de crearle un entorno virtual para encapsular el proyecto, iniciar el demonio crontab con la fecha de ejecución de la tarea del envío de email.


