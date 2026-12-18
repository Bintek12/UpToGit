# sd_card_spi.py
import spidev
import time


class SDCardSPI:
    """
    Controlador SPI de tarjeta SD para Raspberry Pi Linux (spidev).
    Usa /dev/spidev0.1 (CE1 = GPIO7), compartiendo MOSI/SCK con la TFT.
    
    Solo proporciona readblocks/writeblocks (sectores de 512 bytes).
    Para operaciones de archivos, necesitas un analizador FAT encima.
    """
    
    CMD_TIMEOUT = 100
    R1_IDLE_STATE = 1 << 0
    R1_ILLEGAL_COMMAND = 1 << 2
    
    def __init__(self, bus=0, device=1, baudrate=1320000):
        self.spi = spidev.SpiDev()
        self.spi.open(bus, device)
        self.spi.max_speed_hz = 100000   # Inicialización lenta
        self.spi.mode = 0
        
        self.cdv = 512
        self.sectors = 0
        self._init_card(baudrate)
    
    def _init_card(self, baudrate):
        # 1) Enviar 80+ pulsos de reloj con CS alto
        self.spi.xfer2([0xFF] * 16)
        
        # 2) CMD0: reset
        if self._cmd(0, 0, 0x95) != self.R1_IDLE_STATE:
            if self._cmd(0, 0, 0x95) != self.R1_IDLE_STATE:
                raise OSError("No se detecta tarjeta SD")
        
        # 3) CMD8: verificar voltaje
        r = self._cmd(8, 0x01AA, 0x87, final=4)
        if r == self.R1_IDLE_STATE:
            self._init_card_v2()
        elif r == (self.R1_IDLE_STATE | self.R1_ILLEGAL_COMMAND):
            self._init_card_v1()
        else:
            raise OSError("Respuesta CMD8 anormal")
        
        # 4) CMD9: leer CSD
        if self._cmd(9, 0, 0, final=0, release=False) != 0:
            raise OSError("No se pudo leer CSD")
        csd = bytearray(16)
        self._readinto(csd)
        
        if csd[0] & 0xC0 == 0x40:          # SDHC/SDXC
            self.sectors = ((csd[8] << 8 | csd[9]) + 1) * 1024
            self.cdv = 1
        elif csd[0] & 0xC0 == 0x00:        # SDSC <=2GB
            c_size = (csd[6] & 0b11) << 10 | csd[7] << 2 | csd[8] >> 6
            c_size_mult = (csd[9] & 0b11) << 1 | csd[10] >> 7
            read_bl_len = csd[5] & 0b1111
            capacity = (c_size + 1) * (2 ** (c_size_mult + 2)) * (2 ** read_bl_len)
            self.sectors = capacity // 512
            self.cdv = 512
        else:
            raise OSError("Formato CSD no soportado")
        
        # 5) Cambiar a alta velocidad
        self.spi.max_speed_hz = baudrate
    
    def _init_card_v1(self):
        for _ in range(self.CMD_TIMEOUT):
            self._cmd(55, 0, 0)
            if self._cmd(41, 0, 0) == 0:
                return
        raise OSError("Timeout inicializando tarjeta v1")
    
    def _init_card_v2(self):
        for _ in range(self.CMD_TIMEOUT):
            self._cmd(55, 0, 0)
            if self._cmd(41, 0x40000000, 0) == 0:
                return
        raise OSError("Timeout inicializando tarjeta v2")
    
    def _cmd(self, cmd, arg, crc, final=0, release=True):
        packet = [
            0x40 | cmd,
            (arg >> 24) & 0xFF,
            (arg >> 16) & 0xFF,
            (arg >> 8) & 0xFF,
            arg & 0xFF,
            crc,
        ]
        self.spi.xfer2(packet)
        
        for _ in range(self.CMD_TIMEOUT):
            r = self.spi.xfer2([0xFF])[0]
            if not (r & 0x80):
                break
        else:
            if release:
                self.spi.xfer2([0xFF])
            return 0xFF
        
        if final:
            self.spi.xfer2([0xFF] * final)
        
        if release:
            self.spi.xfer2([0xFF])
        
        return r
    
    def _readinto(self, buf):
        for _ in range(self.CMD_TIMEOUT):
            r = self.spi.xfer2([0xFF])[0]
            if r == 0xFE:
                break
        else:
            raise OSError("Timeout esperando token de datos")
        
        for i in range(len(buf)):
            buf[i] = self.spi.xfer2([0xFF])[0]
        
        self.spi.xfer2([0xFF, 0xFF])
    
    def readblocks(self, block_num, buf):
        nblocks = len(buf) // 512
        assert nblocks and not len(buf) % 512, "Longitud de buffer inválida"
        
        if nblocks == 1:
            if self._cmd(17, block_num * self.cdv, 0, release=False) != 0:
                self.spi.xfer2([0xFF])
                raise OSError("Error CMD17")
            self._readinto(buf)
            self.spi.xfer2([0xFF])
        else:
            if self._cmd(18, block_num * self.cdv, 0, release=False) != 0:
                self.spi.xfer2([0xFF])
                raise OSError("Error CMD18")
            
            mv = memoryview(buf)
            offset = 0
            while nblocks:
                self._readinto(mv[offset:offset + 512])
                offset += 512
                nblocks -= 1
            
            self._cmd(12, 0, 0xFF, release=True)
    
    def writeblocks(self, block_num, buf):
        nblocks, err = divmod(len(buf), 512)
        assert nblocks and not err, "Longitud de buffer inválida"
        
        if nblocks == 1:
            if self._cmd(24, block_num * self.cdv, 0, release=False) != 0:
                self.spi.xfer2([0xFF])
                raise OSError("Error CMD24")
            
            self.spi.xfer2([0xFE])
            self.spi.xfer2(list(buf))
            self.spi.xfer2([0xFF, 0xFF])
            
            r = self.spi.xfer2([0xFF])[0]
            if (r & 0x1F) != 0x05:
                raise OSError("Error de escritura de datos")
            
            self.spi.xfer2([0xFF])
        else:
            if self._cmd(25, block_num * self.cdv, 0, release=False) != 0:
                self.spi.xfer2([0xFF])
                raise OSError("Error CMD25")
            
            mv = memoryview(buf)
            offset = 0
            for _ in range(nblocks):
                self.spi.xfer2([0xFC])
                self.spi.xfer2(list(mv[offset:offset + 512]))
                self.spi.xfer2([0xFF, 0xFF])
                
                r = self.spi.xfer2([0xFF])[0]
                if (r & 0x1F) != 0x05:
                    raise OSError("Error de escritura de datos")
                
                self.spi.xfer2([0xFF])
                offset += 512
            
            self.spi.xfer2([0xFD])
            self.spi.xfer2([0xFF])
    
    def close(self):
        self.spi.close()
# fat_reader.py
import struct

# fat_reader.py (parte de sd_card_class.py)
import struct


class FatReader:
    """
    Analizador FAT16/FAT32 mínimo (solo lectura).
    Soporta nombres 8.3 (sin LFN). Suficiente para leer archivos
    con nombres cortos como FOTO.JPG, LOG.TXT, etc.
    """

    def __init__(self, sd):
        self.sd = sd
        self._read_boot_sector()

    def _read_boot_sector(self):
        buf = bytearray(512)
        self.sd.readblocks(0, buf)

        if buf[510] != 0x55 or buf[511] != 0xAA:
            raise OSError("Sector 0 inválido")

        # Detectar si el sector 0 es un boot sector FAT o un MBR.
        # Un boot sector FAT tiene un jump (0xEB o 0xE9) al inicio.
        is_fat_boot = buf[0] in (0xEB, 0xE9)

        if not is_fat_boot:
            # Es un MBR: buscar partición FAT
            partition_lba = None
            for p in range(4):
                off = 446 + p * 16
                ptype = buf[off + 4]
                lba_start = struct.unpack("<I", buf[off + 8:off + 12])[0]
                if ptype in (0x04, 0x06, 0x0B, 0x0C, 0x0E) and lba_start > 0:
                    partition_lba = lba_start
                    break
            if partition_lba is None:
                raise OSError("No se encontró partición FAT en el MBR")
            self.partition_lba = partition_lba
            self.sd.readblocks(partition_lba, buf)
            if buf[510] != 0x55 or buf[511] != 0xAA:
                raise OSError("Boot sector de partición inválido")
        else:
            self.partition_lba = 0

        # A partir de aquí, buf es el boot sector de FAT
        self.bytes_per_sector = struct.unpack("<H", buf[11:13])[0]
        self.sectors_per_cluster = buf[13]
        self.reserved_sectors = struct.unpack("<H", buf[14:16])[0]
        self.num_fats = buf[16]
        self.root_entries = struct.unpack("<H", buf[17:19])[0]
        total_sectors_16 = struct.unpack("<H", buf[19:21])[0]
        self.fat_size_16 = struct.unpack("<H", buf[22:24])[0]
        total_sectors_32 = struct.unpack("<I", buf[32:36])[0]
        self.total_sectors = total_sectors_16 or total_sectors_32

        base = self.partition_lba
        self.fat_start = base + self.reserved_sectors

        if self.fat_size_16 == 0:
            # FAT32
            self.fat_size = struct.unpack("<I", buf[36:40])[0]
            self.root_cluster = struct.unpack("<I", buf[44:48])[0]
            self.fat_type = 32
            self.root_start = None
            self.data_start = self.fat_start + self.num_fats * self.fat_size
        else:
            # FAT16
            self.fat_size = self.fat_size_16
            self.root_start = self.fat_start + self.num_fats * self.fat_size
            self.fat_type = 16
            self.data_start = self.root_start + (self.root_entries * 32) // self.bytes_per_sector

    def _cluster_to_sector(self, cluster):
        return self.data_start + (cluster - 2) * self.sectors_per_cluster

    def _next_cluster(self, cluster):
        """Leer siguiente clúster de la cadena FAT."""
        fat_offset = cluster * (4 if self.fat_type == 32 else 2)
        sector = self.fat_start + (fat_offset // 512)
        offset = fat_offset % 512

        buf = bytearray(512)
        self.sd.readblocks(sector, buf)

        if self.fat_type == 32:
            val = struct.unpack("<I", buf[offset:offset + 4])[0] & 0x0FFFFFFF
            return val if val < 0x0FFFFFF8 else 0xFFFFFFFF
        else:
            val = struct.unpack("<H", buf[offset:offset + 2])[0]
            return val if val < 0xFFF8 else 0xFFFFFFFF

    def _read_cluster(self, cluster):
        """Leer un clúster completo (varios sectores)."""
        data = bytearray()
        for i in range(self.sectors_per_cluster):
            buf = bytearray(512)
            self.sd.readblocks(self._cluster_to_sector(cluster) + i, buf)
            data.extend(buf)
        return data

    def _read_chain(self, start_cluster, size=None):
        """Leer cadena completa de clústeres."""
        data = bytearray()
        cluster = start_cluster
        while cluster != 0xFFFFFFFF and cluster >= 2:
            data.extend(self._read_cluster(cluster))
            cluster = self._next_cluster(cluster)
            if size and len(data) >= size:
                break
        return data[:size] if size else data

    def _parse_dir_entry(self, entry):
        """Parsear una entrada de directorio de 32 bytes."""
        if entry[0] == 0x00:
            return None
        if entry[0] == 0xE5:
            return None  # Entrada libre
        if entry[11] & 0x0F == 0x0F:
            return None  # Entrada LFN (no soportada)

        name = entry[0:8].decode("ascii", errors="ignore").strip()
        ext = entry[8:11].decode("ascii", errors="ignore").strip()
        full_name = f"{name}.{ext}" if ext else name

        attr = entry[11]
        first_cluster_hi = struct.unpack("<H", entry[20:22])[0] if self.fat_type == 32 else 0
        first_cluster_lo = struct.unpack("<H", entry[26:28])[0]
        first_cluster = (first_cluster_hi << 16) | first_cluster_lo
        size = struct.unpack("<I", entry[28:32])[0]

        return {
            "name": full_name,
            "attr": attr,
            "cluster": first_cluster,
            "size": size,
        }

    def _read_root_dir(self):
        """Leer todas las entradas del directorio raíz."""
        entries = []
        if self.fat_type == 16:
            root_sectors = (self.root_entries * 32 + 511) // 512
            for s in range(root_sectors):
                buf = bytearray(512)
                self.sd.readblocks(self.root_start + s, buf)
                for i in range(0, 512, 32):
                    e = self._parse_dir_entry(buf[i:i + 32])
                    if e:
                        entries.append(e)
        else:
            data = self._read_chain(self.root_cluster)
            for i in range(0, len(data), 32):
                e = self._parse_dir_entry(data[i:i + 32])
                if e:
                    entries.append(e)
        return entries

    def list_files(self):
        """Listar todos los archivos del directorio raíz."""
        return [e["name"] for e in self._read_root_dir() if not (e["attr"] & 0x10)]

    def find_file(self, name):
        """Buscar archivo por nombre (case-insensitive, 8.3)."""
        name_upper = name.upper()
        for e in self._read_root_dir():
            if e["name"].upper() == name_upper:
                return e
        return None

    def read_file(self, name):
        """Leer contenido completo de un archivo."""
        entry = self.find_file(name)
        if not entry:
            raise FileNotFoundError(f"Archivo no encontrado: {name}")
        if entry["attr"] & 0x10:
            raise OSError(f"{name} es un directorio")
        if entry["size"] == 0:
            return b""
        return bytes(self._read_chain(entry["cluster"], entry["size"]))

# fat_reader.py (parte de sd_card_class.py)
import struct


class FatReader:
    """
    Analizador FAT16/FAT32 mínimo (solo lectura).
    Soporta nombres 8.3 (sin LFN). Suficiente para leer archivos
    con nombres cortos como FOTO.JPG, LOG.TXT, etc.
    """

    def __init__(self, sd):
        self.sd = sd
        self._read_boot_sector()

    def _read_boot_sector(self):
        buf = bytearray(512)
        self.sd.readblocks(0, buf)

        if buf[510] != 0x55 or buf[511] != 0xAA:
            raise OSError("Sector 0 inválido")

        # Detectar si el sector 0 es un boot sector FAT o un MBR.
        # Un boot sector FAT tiene un jump (0xEB o 0xE9) al inicio.
        is_fat_boot = buf[0] in (0xEB, 0xE9)

        if not is_fat_boot:
            # Es un MBR: buscar partición FAT
            partition_lba = None
            for p in range(4):
                off = 446 + p * 16
                ptype = buf[off + 4]
                lba_start = struct.unpack("<I", buf[off + 8:off + 12])[0]
                if ptype in (0x04, 0x06, 0x0B, 0x0C, 0x0E) and lba_start > 0:
                    partition_lba = lba_start
                    break
            if partition_lba is None:
                raise OSError("No se encontró partición FAT en el MBR")
            self.partition_lba = partition_lba
            self.sd.readblocks(partition_lba, buf)
            if buf[510] != 0x55 or buf[511] != 0xAA:
                raise OSError("Boot sector de partición inválido")
        else:
            self.partition_lba = 0

        # A partir de aquí, buf es el boot sector de FAT
        self.bytes_per_sector = struct.unpack("<H", buf[11:13])[0]
        self.sectors_per_cluster = buf[13]
        self.reserved_sectors = struct.unpack("<H", buf[14:16])[0]
        self.num_fats = buf[16]
        self.root_entries = struct.unpack("<H", buf[17:19])[0]
        total_sectors_16 = struct.unpack("<H", buf[19:21])[0]
        self.fat_size_16 = struct.unpack("<H", buf[22:24])[0]
        total_sectors_32 = struct.unpack("<I", buf[32:36])[0]
        self.total_sectors = total_sectors_16 or total_sectors_32

        base = self.partition_lba
        self.fat_start = base + self.reserved_sectors

        if self.fat_size_16 == 0:
            # FAT32
            self.fat_size = struct.unpack("<I", buf[36:40])[0]
            self.root_cluster = struct.unpack("<I", buf[44:48])[0]
            self.fat_type = 32
            self.root_start = None
            self.data_start = self.fat_start + self.num_fats * self.fat_size
        else:
            # FAT16
            self.fat_size = self.fat_size_16
            self.root_start = self.fat_start + self.num_fats * self.fat_size
            self.fat_type = 16
            self.data_start = self.root_start + (self.root_entries * 32) // self.bytes_per_sector

    def _cluster_to_sector(self, cluster):
        return self.data_start + (cluster - 2) * self.sectors_per_cluster

    def _next_cluster(self, cluster):
        """Leer siguiente clúster de la cadena FAT."""
        fat_offset = cluster * (4 if self.fat_type == 32 else 2)
        sector = self.fat_start + (fat_offset // 512)
        offset = fat_offset % 512

        buf = bytearray(512)
        self.sd.readblocks(sector, buf)

        if self.fat_type == 32:
            val = struct.unpack("<I", buf[offset:offset + 4])[0] & 0x0FFFFFFF
            return val if val < 0x0FFFFFF8 else 0xFFFFFFFF
        else:
            val = struct.unpack("<H", buf[offset:offset + 2])[0]
            return val if val < 0xFFF8 else 0xFFFFFFFF

    def _read_cluster(self, cluster):
        """Leer un clúster completo (varios sectores)."""
        data = bytearray()
        for i in range(self.sectors_per_cluster):
            buf = bytearray(512)
            self.sd.readblocks(self._cluster_to_sector(cluster) + i, buf)
            data.extend(buf)
        return data

    def _read_chain(self, start_cluster, size=None):
        """Leer cadena completa de clústeres."""
        data = bytearray()
        cluster = start_cluster
        while cluster != 0xFFFFFFFF and cluster >= 2:
            data.extend(self._read_cluster(cluster))
            cluster = self._next_cluster(cluster)
            if size and len(data) >= size:
                break
        return data[:size] if size else data

    def _parse_dir_entry(self, entry):
        """Parsear una entrada de directorio de 32 bytes."""
        if entry[0] == 0x00:
            return None
        if entry[0] == 0xE5:
            return None  # Entrada libre
        if entry[11] & 0x0F == 0x0F:
            return None  # Entrada LFN (no soportada)

        name = entry[0:8].decode("ascii", errors="ignore").strip()
        ext = entry[8:11].decode("ascii", errors="ignore").strip()
        full_name = f"{name}.{ext}" if ext else name

        attr = entry[11]
        first_cluster_hi = struct.unpack("<H", entry[20:22])[0] if self.fat_type == 32 else 0
        first_cluster_lo = struct.unpack("<H", entry[26:28])[0]
        first_cluster = (first_cluster_hi << 16) | first_cluster_lo
        size = struct.unpack("<I", entry[28:32])[0]

        return {
            "name": full_name,
            "attr": attr,
            "cluster": first_cluster,
            "size": size,
        }

    def _read_root_dir(self):
        """Leer todas las entradas del directorio raíz."""
        entries = []
        if self.fat_type == 16:
            root_sectors = (self.root_entries * 32 + 511) // 512
            for s in range(root_sectors):
                buf = bytearray(512)
                self.sd.readblocks(self.root_start + s, buf)
                for i in range(0, 512, 32):
                    e = self._parse_dir_entry(buf[i:i + 32])
                    if e:
                        entries.append(e)
        else:
            data = self._read_chain(self.root_cluster)
            for i in range(0, len(data), 32):
                e = self._parse_dir_entry(data[i:i + 32])
                if e:
                    entries.append(e)
        return entries

    def list_files(self):
        """Listar todos los archivos del directorio raíz."""
        return [e["name"] for e in self._read_root_dir() if not (e["attr"] & 0x10)]

    def find_file(self, name):
        """Buscar archivo por nombre (case-insensitive, 8.3)."""
        name_upper = name.upper()
        for e in self._read_root_dir():
            if e["name"].upper() == name_upper:
                return e
        return None

    def read_file(self, name):
        """Leer contenido completo de un archivo."""
        entry = self.find_file(name)
        if not entry:
            raise FileNotFoundError(f"Archivo no encontrado: {name}")
        if entry["attr"] & 0x10:
            raise OSError(f"{name} es un directorio")
        if entry["size"] == 0:
            return b""
        return bytes(self._read_chain(entry["cluster"], entry["size"]))