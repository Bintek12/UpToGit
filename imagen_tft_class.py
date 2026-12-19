# imagen_tft_class.py
import io
import os
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont


class PantallaConFondo:
    """
    Clase base: mantiene una imagen de fondo PIL y la dibuja en la TFT.
    Guarda en `self.ultima_imagen` el último frame renderizado,
    para poder capturarlo/salvarlo como JPG en cualquier momento.
    """

    def __init__(self, disp, ruta_fondo=None, x=0, y=0, ancho=None, alto=None):
        self.disp = disp
        self.fondo = Image.new("RGB", (disp.width, disp.height), (0, 0, 0))
        self.ultima_imagen = self.fondo.copy()      # <-- NUEVO: último frame

        if ruta_fondo:
            img = Image.open(ruta_fondo).convert("RGB")
            if ancho is None:
                ancho = img.width
            if alto is None:
                alto = img.height
            img = img.resize((ancho, alto), Image.BICUBIC)
            self.fondo.paste(img, (x, y))
            self.ultima_imagen = self.fondo.copy()

    def render(self, textos):
        """
        textos: lista de dicts con 'texto', 'pos', 'tamano', 'color',
                'fondo', 'fuente'.
        Construye el frame, lo guarda en self.ultima_imagen y lo envía a la TFT.
        """
        pantalla = self.fondo.copy()
        draw = ImageDraw.Draw(pantalla)

        for t in textos:
            texto = str(t["texto"])
            fuente = t.get("fuente") or ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                t.get("tamano", 14),
            )
            pos = t["pos"]

            if t.get("fondo"):
                bbox = draw.textbbox(pos, texto, font=fuente)
                draw.rectangle(
                    (bbox[0] - 2, bbox[1] - 2, bbox[2] + 2, bbox[3] + 2),
                    fill=t["fondo"],
                )

            draw.text(pos, texto, font=fuente,
                      fill=t.get("color", (255, 255, 255)))

        # 1) guardar el frame ANTES de enviarlo a la TFT
        self.ultima_imagen = pantalla

        # 2) enviar a la TFT (lo que ya hacías)
        self.disp.display(pantalla)

    def guardar_captura(self, carpeta="capturas_tft", calidad=95):
        """
        Guarda self.ultima_imagen como JPG en `carpeta`.
        Devuelve la ruta del archivo creado.
        """
        os.makedirs(carpeta, exist_ok=True)
        nombre = datetime.now().strftime("tft_%Y%m%d_%H%M%S.jpg")
        ruta = os.path.join(carpeta, nombre)
        self.ultima_imagen.save(ruta, "JPEG", quality=calidad)
        return ruta


class PantallaSD(PantallaConFondo):
    """
    Pantalla con fondo cargado desde la SD (FatReader).
    Hereda todo de PantallaConFondo: render(), ultima_imagen, guardar_captura().
    """

    def __init__(self, disp, fat, nombre_archivo, x=0, y=0, ancho=None, alto=None):
        # No llamamos a super().__init__ con ruta_fondo porque el fondo
        # viene de la SD, no del sistema de archivos.
        self.disp = disp
        self.fat = fat
        self.fondo = Image.new("RGB", (disp.width, disp.height), (0, 0, 0))
        self.ultima_imagen = self.fondo.copy()      # <-- NUEVO
        self.cambiar_fondo(nombre_archivo, x, y, ancho, alto)

    def cambiar_fondo(self, nombre_archivo, x=0, y=0, ancho=None, alto=None):
        data = self.fat.read_file(nombre_archivo)
        img = Image.open(io.BytesIO(data)).convert("RGB")
        if ancho is None:
            ancho = img.width
        if alto is None:
            alto = img.height
        img = img.resize((ancho, alto), Image.BICUBIC)
        self.fondo = Image.new("RGB", (self.disp.width, self.disp.height), (0, 0, 0))
        self.fondo.paste(img, (x, y))
        self.ultima_imagen = self.fondo.copy()