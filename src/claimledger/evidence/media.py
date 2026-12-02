import argparse
import base64
from io import BytesIO
from pathlib import Path
from typing import Literal

from PIL import Image, ImageDraw, ImageFont

from claimledger.contracts import Contract
from claimledger.settings import FIXTURES

type MediaKind = Literal["label", "receipt", "photo"]


class MediaFixture(Contract):
    media_id: str
    kind: MediaKind
    filename: str | None = None
    lines: tuple[str, ...] = ()
    glare: bool = False


class VisualReading(Contract):
    readable: bool
    model: str | None = None
    batch_code: str | None = None
    serial_number: str | None = None
    bill_number: str | None = None
    visual_form: str | None = None


MANIFEST = FIXTURES / "media" / "manifest.json"


def load_media() -> dict[str, MediaFixture]:
    import json

    return {
        **{
            path.name: MediaFixture(media_id=path.name, kind="photo", filename=path.name)
            for path in (FIXTURES / "public-cases").glob("*.jpg")
        },
        **{
            item.media_id: item
            for raw in json.loads(MANIFEST.read_text(encoding="utf-8"))
            if (item := MediaFixture.model_validate(raw))
        },
    }


def render_media(item: MediaFixture) -> bytes:
    if item.filename:
        return (FIXTURES / "public-cases" / item.filename).read_bytes()
    image = Image.new("RGB", (640, 360), "#30373b" if item.kind == "label" else "#3e4744")
    draw = ImageDraw.Draw(image)
    body = "#d7d6cb" if item.kind == "label" else "#f1ede0"
    draw.polygon(((46, 47), (590, 39), (608, 306), (37, 318)), fill=body)
    draw.rounded_rectangle((66, 67, 572, 286), 9, outline="#454842", width=2)
    draw.text(
        (93, 87),
        "APPLIANCE IDENTITY" if item.kind == "label" else "PAYMENT RECORD",
        font=ImageFont.load_default(size=25),
        fill="#242726",
    )
    draw.line((91, 132, 547, 132), fill="#585c58", width=2)
    for index, line in enumerate(item.lines):
        draw.text(
            (96, 151 + index * 31), line, font=ImageFont.load_default(size=23), fill="#202020"
        )
    if item.glare:
        draw.polygon(((78, 145), (557, 139), (568, 266), (82, 278)), fill="#fffefa")
        draw.polygon(((280, 62), (343, 61), (439, 279), (379, 281)), fill="#ffffff")
    image = image.transform((640, 360), Image.Transform.AFFINE, (1, 0.055, -9, -0.012, 1, 4))
    output = BytesIO()
    image.save(output, "PNG", compress_level=9)
    return output.getvalue()


def media_url(item: MediaFixture) -> str:
    mime = "image/jpeg" if item.filename else "image/png"
    return f"data:{mime};base64," + base64.b64encode(render_media(item)).decode("ascii")


def main() -> None:
    parser = argparse.ArgumentParser(description="Render deterministic evidence images")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for item in load_media().values():
        (args.output / (item.filename or f"{item.media_id}.png")).write_bytes(render_media(item))


if __name__ == "__main__":
    main()
