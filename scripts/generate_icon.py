"""Gera os ícones oficiais do Setup Hub (`assets/icon.png` e `assets/icon.ico` multi-resolução)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"


def render_setup_hub_icon(size: int = 256) -> Image.Image:
    """Renderiza em supersampling 4x um ícone minimalista Geist Dark com detalhes azul elétrico (#3291ff)."""
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(s * 0.06)
    radius = int(s * 0.22)
    border_w = max(4, int(s * 0.024))

    # Fundo escuro arredondado estilo Geist (#0d0e11) com borda discreta
    draw.rounded_rectangle(
        [pad, pad, s - pad, s - pad],
        radius=radius,
        fill=(14, 15, 18, 255),
        outline=(44, 48, 56, 255),
        width=border_w,
    )

    # Brilho sutil superior azul elétrico (#3291ff) em anel interno
    glow_pad = pad + int(s * 0.04)
    draw.rounded_rectangle(
        [glow_pad, glow_pad, s - glow_pad, s - glow_pad],
        radius=max(8, radius - int(s * 0.035)),
        outline=(50, 145, 255, 64),
        width=max(2, int(s * 0.012)),
    )

    # 3 trilhos de controle (emblema minimalista de hub de periféricos)
    x1 = int(s * 0.24)
    x2 = int(s * 0.76)
    track_h = max(6, int(s * 0.058))
    knob_r = max(12, int(s * 0.088))

    rows = [
        (0.32, 0.39, (237, 237, 237, 255), False),
        (0.50, 0.65, (50, 145, 255, 255), True),   # trilha central destacada em azul elétrico #3291ff
        (0.68, 0.45, (237, 237, 237, 255), False),
    ]

    for y_frac, knob_frac, knob_color, accent_track in rows:
        cy = int(s * y_frac)
        kx = int(s * knob_frac)

        # Trilha base
        draw.rounded_rectangle(
            [x1, cy - track_h // 2, x2, cy + track_h // 2],
            radius=track_h // 2,
            fill=(58, 62, 72, 255),
        )
        # Preenchimento ativo à esquerda do knob
        fill_color = (50, 145, 255, 255) if accent_track else (228, 231, 238, 235)
        draw.rounded_rectangle(
            [x1, cy - track_h // 2, kx, cy + track_h // 2],
            radius=track_h // 2,
            fill=fill_color,
        )
        # Halo suave no knob central
        if accent_track:
            halo_r = int(knob_r * 1.38)
            draw.ellipse([kx - halo_r, cy - halo_r, kx + halo_r, cy + halo_r], fill=(50, 145, 255, 70))

        # Knob circular
        draw.ellipse(
            [kx - knob_r, cy - knob_r, kx + knob_r, cy + knob_r],
            fill=knob_color,
            outline=(14, 15, 18, 255),
            width=max(4, int(s * 0.018)),
        )

    return img.resize((size, size), Image.Resampling.LANCZOS)


def generate_icons(output_dir: Path = ASSETS_DIR) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    png_path = output_dir / "icon.png"
    ico_path = output_dir / "icon.ico"

    master = render_setup_hub_icon(256)
    master.save(png_path, format="PNG")
    master.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    return ico_path, png_path


if __name__ == "__main__":
    ico, png = generate_icons()
    print(f"[OK] Ícones gerados: {ico} e {png}")
