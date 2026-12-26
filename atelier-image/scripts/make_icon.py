"""Crée atelier.ico (cadre et courbe vectorielle) pour le raccourci Windows."""

from pathlib import Path

from PIL import Image, ImageDraw

image = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((8, 8, 248, 248), 44, fill=(31, 95, 139))
draw.polygon([(36, 200), (100, 108), (146, 166), (176, 132), (220, 200)], fill=(255, 255, 255))
draw.ellipse((160, 52, 204, 96), fill=(255, 214, 102))
image.save(Path(__file__).resolve().parent.parent / "atelier.ico",
           sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)])
print("icone creee")
