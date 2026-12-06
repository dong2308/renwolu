"""生成摄像机图标 assets/app.ico。"""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024


def make() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((32, 32, S - 32, S - 32), radius=225, fill="#e5484d")

    # 机身
    draw.rounded_rectangle((143, 307, 614, 717), radius=71, fill="#ffffff")
    # 镜头
    draw.ellipse((256, 419, 440, 603), fill="#e5484d")
    # 右侧取景器
    draw.polygon([(635, 389), (860, 287), (860, 737), (635, 635)], fill="#ffffff")
    return img


if __name__ == "__main__":
    out = Path("assets") / "app.ico"
    out.parent.mkdir(parents=True, exist_ok=True)
    make().save(out, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                                          (64, 64), (128, 128), (256, 256)])
    print("SAVED", out, out.stat().st_size)
