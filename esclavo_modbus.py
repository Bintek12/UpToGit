import time
from pyModbusTCP.server import ModbusServer, DataBank

# Configuración del servidor (0.0.0.0 escucha en todas las interfaces de red)
HOST = "0.0.0.0"
PORT = 502  # Cambia a 502 si el maestro exige el puerto estándar

class BancoDatosPersonalizado(DataBank):
    def __init__(self):
        super().__init__(coils_size=100, h_regs_size=100)

    def on_holding_registers_change(self, address, from_value, to_value, srv_info):
        print(f"Escritura en Holding Register [{address}]: {from_value} -> {to_value}")

    def on_coils_change(self, address, from_value, to_value, srv_info):
        print(f"Escritura en Coil [{address}]: {from_value} -> {to_value}")

server = ModbusServer(host=HOST, port=PORT, no_block=True, data_bank=BancoDatosPersonalizado())

try:
    print(f"Iniciando esclavo Modbus TCP en {HOST}:{PORT}...")
    server.start()
    print("Servidor activo. Presiona Ctrl+C para detener.")

    contador = 0
    while True:
        # Actualiza el registro 0 con un contador de prueba
        server.data_bank.set_holding_registers(41, [contador])
        server.data_bank.set_holding_registers(42, [23])
        server.data_bank.set_holding_registers(43, [100])
        server.data_bank.set_holding_registers(44, [200])
        server.data_bank.set_holding_registers(45, [300])

        # Alterna la bobina 0 cada ciclo
        server.data_bank.set_coils(1, [bool(contador % 2)])
        server.data_bank.set_coils(2, [bool(1)])
        server.data_bank.set_coils(3, [bool(1)])
        server.data_bank.set_coils(4, [bool(0)])
        server.data_bank.set_coils(5, [bool(0)])
        contador = (contador + 1) % 65536
        time.sleep(15)

except KeyboardInterrupt:
    print("\nDeteniendo servidor...")
finally:
    server.stop()
    print("Servidor detenido.")
