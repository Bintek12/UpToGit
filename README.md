         RASPBERRY Pi


Que hice con la RaspberryPi:
Resumen de las tareas
1.	Quemar el sistema Opertivo en la micro SD para arrancar el RaspberryPi  
2.	Crear habilitar SSH y crear Usuario. (No dispongo de display y teclado)   
3.	Crear un servicio para que se ejecute siempre llamado telegram-bot.servive  
4.	Crear el Sript telegram_bot.py   
5.	Crear el scrip enviar_correo_dinamico.py  
6.	Crear la tarea en el crontab para que ejecute enviar_correo_dinamico.py  
7.	Conectar la pantalla TFT a los pines GPIO  
8.	Realizar las pruebas de funcionamiento  

QUEMAR EL SISTEMA OPERATIVO


HBILITAR SSH Y USUARIO


CREAR SERVICIO

SCRIPT DE TELEGRAM


El script de Python llamado telegram_bot.py  toma de la API de telegram cada último mensaje que llegan, los procesa para extraer los comandos con el formato
 /comando  < parámetro> 
De esta forma se ejecuta las acciones definidas en los comandos con los parámetros de decisión o sin ellos en algunos casos.
Los comandos son destinados para que la RaspberryPi maneje sus pines de entrada/salida y realice comunicación con otros sistemas y solo le llegaran desde el boot de telegram.
/start 		envía todas las acciones posibles para facilitar la comprensión de cada comando.  
Integración del Software y Hardware.
La raspberryPi tiene acoplada los pines GPIO correspondientes, el harware de una pantalla TFT de 1,8pulgadas, en ella se puede escribir un mensaje enviado por el bot de Telegram o mostrar imágenes
Los comandos que interactuan con la TFT son:
 /imagen 			Envía una imagen previamente almacenada en la SD para el bot de Telegram, que puede ser la última foto tomada por una cámara  
/mess <texto >		Escribe el mensaje text en la pantalla 128*160 de la TFT  
/clear 				para dejar limpia la pantalla.  
/brillo <valor>  		establece la iluminación de la pantalla en un rango de 0 a 100%  
De esta manera la pantalla modifica el brillo, para ello se utiliza en el control de la iluminación el ping GPIO18, pin físico el 12 que actúa como un modulador de ancho de pulso, lo que resulta una variación promedio del voltaje en ese pin. 
También puedes tomar una foto y enviarla por telegram, sin comando ninguno la RaspberryPi detecta el formato quellega y combierte la imagen al formato adecuado y al tamaño correcto para la TFT de 1,8pulgadas y 256 colores.


Existe otro comando importante y es para solicitarle que envie un email al buzon con datos estadísticos de memoria, carga de CPU, estado de la memoria.
/email			envía email al buzon bruno.cm8bak@gmail.com  


 de para ello se ejecuta el Scrip en Python enviar_correo_dinamico.py se programó independiente, pues en el cron del sistema operativo se ejecuta una tarea diaria a las 8 am de enviar el estado del RaspberryP.
El resto de los comandos están destinados un grupo a la interracion con el Harwar mediante interrogación directa de los pines como
/pines                      retorna estado de todos los pines Entrada/Salida  
/estado                    retorna el estado de los pines de entrada  
/set (pin),(Hi/Low)   fija el valor de un pin a Hi/Low  
/togle (pin)              Invierte el estado del pin  
/leer (pin)                retorna el estado de un pin  

---


Y el otro grupo a la comunicación con otros Hardware por protocolo Modbus RTU via serial RS232 o RS482 y por protocolo Modbus TCP via red IP
/modbus  (ID),(TIPO),(DIR),(VALOR)  
/modbusTCP (TIPO),(DIR),(VALOR)  
El ultimo comando menos importante es 
/ping    retorna pong  
Pero no es necesario, las respuestas de los otros comandos indican que el RaspberryPi esta activo, funcionando e interactuando el servicio.
Para que todo esto funcionara fue necesario instalar las librerías necesarias, además de crearle un entorno virtual para encapsular el proyecto, iniciar el demonio crontab con la fecha de ejecución de la tarea del envío de email.

