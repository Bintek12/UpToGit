# imagen_tft_class.py
import io
from PIL import Image, ImageDraw, ImageFont


class PantallaConFondo:
    def __init__(self, disp, ruta_fondo=None, x=0, y=0, ancho=None, alto=None):
        self.disp = disp
        self.fondo = Image.new("RGB", (disp.width, disp.height), (0, 0, 0))
        if ruta_fondo:
            img = Image.open(ruta_fondo).convert("RGB")
            if ancho is None: ancho = img.width
            if alto is None:  alto = img.height
            img = img.resize((ancho, alto), Image.BICUBIC)
            self.fondo.paste(img, (x, y))

    def render(self, textos):
        """textos: lista de dicts con 'texto', 'pos', 'tamano', 'color', 'fondo', 'fuente'."""
        pantalla = self.fondo.copy()
        draw = ImageDraw.Draw(pantalla)
        for t in textos:
            texto = str(t["texto"])
            fuente = t.get("fuente") or ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                t.get("tamano", 14)
            )
            pos = t["pos"]
            if t.get("fondo"):
                bbox = draw.textbbox(pos, t["texto"], font=fuente)
                draw.rectangle(
                    (bbox[0] - 2, bbox[1] - 2, bbox[2] + 2, bbox[3] + 2),
                    fill=t["fondo"]
                )
            draw.text(pos, t["texto"], font=fuente, fill=t.get("color", (255, 255, 255)))
        self.disp.display(pantalla)


class PantallaSD(PantallaConFondo):
    def __init__(self, disp, fat, nombre_archivo, x=0, y=0, ancho=None, alto=None):
        self.disp = disp
        self.fat = fat
        self.fondo = Image.new("RGB", (disp.width, disp.height), (0, 0, 0))
        self.cambiar_fondo(nombre_archivo, x, y, ancho, alto)

    def cambiar_fondo(self, nombre_archivo, x=0, y=0, ancho=None, alto=None):
        data = self.fat.read_file(nombre_archivo)
        img = Image.open(io.BytesIO(data)).convert("RGB")
        if ancho is None: ancho = img.width
        if alto is None:  alto = img.height
        img = img.resize((ancho, alto), Image.BICUBIC)
        self.fondo = Image.new("RGB", (self.disp.width, self.disp.height), (0, 0, 0))
        self.fondo.paste(img, (x, y))