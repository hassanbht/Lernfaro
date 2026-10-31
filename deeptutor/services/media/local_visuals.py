"""Deterministic abstract scene visuals, rendered locally.

This is the visual half of a lesson scene for the phase in which no external
image provider is approved. It draws **diagrams**, not pictures: shapes,
arrows, bars and labelled panels. That is a deliberate product choice, not a
temporary placeholder — a lesson about fractions is served by a divided circle,
and an abstract diagram is honest about what it is in a way a synthetic photo of
a child never could be.

What it will not do
-------------------
* **No faces, avatars or photographic content.** There is no template that draws
  a person, and no path that accepts an image to composite.
* **No network.** Nothing here opens a socket.
* **No caller-supplied drawing instructions.** A caller names a *template* and
  supplies bounded text; it cannot supply SVG, a drawing script, a filter chain
  or a colour it invented. Colours come from a fixed palette selected by a hash
  of the scene id, so the same scene always looks the same and an untrusted
  string cannot pick an invisible colour on a dark background.
* **No font fallback surprises.** Labels are only drawn when the string is
  Latin-only and short. Persian/Arabic text needs a shaping engine
  (``libraqm``); when the installed Pillow lacks it, glyphs would be rendered
  disconnected and in visual-order-reversed, so the label is *omitted* and the
  scene record says the diagram is unlabelled. A wrong-looking word is worse
  than a clean diagram.

Everything is a pure function of the spec: same spec, same bytes.
"""

from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass, field
import random
from typing import Any, Iterable, Mapping

#: Scene templates this renderer supports. The plan's ``visual_direction`` is
#: mapped onto these; an unknown direction falls back to ``concept``.
TEMPLATES: tuple[str, ...] = (
    "concept",
    "sequence",
    "comparison",
    "relationship",
    "chart",
    "summary",
)

#: ``visual_direction`` values produced by the lesson planner, and the diagram
#: that expresses each one. Kept explicit so a new direction is a decision, not
#: an accidental fallback.
DIRECTION_TEMPLATES: dict[str, str] = {
    "workedExample": "sequence",
    "diagramAndDefinition": "relationship",
    "keyTermsList": "comparison",
    "structureSketch": "concept",
    "sourceExcerptScene": "summary",
}

#: Dark-on-light and light-on-dark pairs. The renderer picks one pair per scene
#: from the scene id, so a lesson has visual variety without letting a caller
#: choose colours.
PALETTES: tuple[dict[str, str], ...] = (
    {
        "background": "#F8FAFC",
        "ink": "#0F172A",
        "muted": "#94A3B8",
        "accent": "#2563EB",
        "accent_soft": "#DBEAFE",
        "line": "#CBD5E1",
    },
    {
        "background": "#0F172A",
        "ink": "#F8FAFC",
        "muted": "#64748B",
        "accent": "#38BDF8",
        "accent_soft": "#1E293B",
        "line": "#334155",
    },
    {
        "background": "#FFFBEB",
        "ink": "#422006",
        "muted": "#B45309",
        "accent": "#D97706",
        "accent_soft": "#FEF3C7",
        "line": "#FCD34D",
    },
    {
        "background": "#F5F3FF",
        "ink": "#1E1B4B",
        "muted": "#7C3AED",
        "accent": "#6D28D9",
        "accent_soft": "#EDE9FE",
        "line": "#C4B5FD",
    },
)

MIN_WIDTH, MAX_WIDTH = 640, 1920
MIN_HEIGHT, MAX_HEIGHT = 360, 1080
MAX_ITEMS = 6
MAX_LABEL_CHARS = 40


class VisualSpecError(ValueError):
    """A scene spec that this renderer refuses to draw."""


class VisualRendererUnavailable(RuntimeError):
    """Pillow is not importable, so no local diagram can be produced."""


def _pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:  # pragma: no cover - exercised only on a bare host
        raise VisualRendererUnavailable(
            "Local diagram rendering needs Pillow, which is not importable on this server."
        ) from exc
    return Image, ImageDraw, ImageFont


def shaping_available() -> bool:
    """Whether Pillow can shape complex scripts (Persian/Arabic) correctly."""

    try:
        from PIL import features

        return bool(features.check("raqm"))
    except Exception:  # pragma: no cover - old Pillow
        return False


def _sanitize_label(value: object) -> str:
    """A bounded, printable, single-line label or an empty string.

    Control characters are dropped, whitespace is collapsed, and anything that
    looks like markup is removed outright: these strings end up drawn on a
    canvas, and a label is not a place to carry a payload.
    """

    text = "".join(
        character
        for character in str(value or "")
        if character.isprintable() or character == " "
    )
    text = " ".join(text.split())
    for token in ("<", ">", "{", "}", "\\", "`"):
        text = text.replace(token, "")
    return text[:MAX_LABEL_CHARS]


def _label_drawable(label: str) -> bool:
    """Whether this label can be drawn without broken shaping."""

    if not label:
        return False
    if label.isascii():
        return True
    return shaping_available()


@dataclass(frozen=True, slots=True)
class VisualSpec:
    """One scene's diagram, fully specified and bounded.

    Construct through :func:`spec_from_scene` (which derives it from the plan)
    or directly with validated values; every field is re-validated in
    :func:`__post_init__` so a hand-built spec cannot escape the limits.
    """

    scene_id: str
    template: str = "concept"
    order: int = 0
    title: str = ""
    items: tuple[str, ...] = ()
    values: tuple[float, ...] = ()
    width: int = 1280
    height: int = 720
    seed: int = 0

    def __post_init__(self) -> None:
        if not self.scene_id or not self.scene_id.replace("-", "").replace("_", "").isalnum():
            raise VisualSpecError("A scene needs a simple identifier to be drawn.")
        if self.template not in TEMPLATES:
            raise VisualSpecError(f"Unknown diagram template: {self.template!r}.")
        if not MIN_WIDTH <= int(self.width) <= MAX_WIDTH:
            raise VisualSpecError(f"Diagram width must be {MIN_WIDTH}-{MAX_WIDTH} pixels.")
        if not MIN_HEIGHT <= int(self.height) <= MAX_HEIGHT:
            raise VisualSpecError(f"Diagram height must be {MIN_HEIGHT}-{MAX_HEIGHT} pixels.")
        if len(self.items) > MAX_ITEMS:
            raise VisualSpecError(f"A diagram shows at most {MAX_ITEMS} items.")
        for value in self.values:
            if value != value or value in (float("inf"), float("-inf")):
                raise VisualSpecError("Chart values must be finite numbers.")

    @property
    def palette(self) -> Mapping[str, str]:
        """A fixed palette chosen by scene id — stable, and never caller-chosen."""

        digest = hashlib.sha256(self.scene_id.encode("utf-8")).digest()
        return PALETTES[digest[0] % len(PALETTES)]

    def as_dict(self) -> dict[str, Any]:
        return {
            "scene_id": self.scene_id,
            "template": self.template,
            "order": self.order,
            "width": self.width,
            "height": self.height,
            "items": len(self.items),
            "labelled": _label_drawable(_sanitize_label(self.title))
            or any(_label_drawable(_sanitize_label(item)) for item in self.items),
        }


def spec_from_scene(
    *,
    scene_id: str,
    direction: str = "",
    order: int = 0,
    title: str = "",
    items: Iterable[str] = (),
    values: Iterable[float] = (),
    width: int = 1280,
    height: int = 720,
) -> VisualSpec:
    """Build a spec for one scene from planner output.

    The template comes from the plan's ``visual_direction``; the caller cannot
    choose a template that draws something this module does not offer.
    """

    template = DIRECTION_TEMPLATES.get(str(direction or "").strip(), "concept")
    cleaned_items = tuple(_sanitize_label(item) for item in items)[:MAX_ITEMS]
    return VisualSpec(
        scene_id=str(scene_id),
        template=template,
        order=int(order),
        title=_sanitize_label(title),
        items=tuple(item for item in cleaned_items if item),
        values=tuple(float(value) for value in values)[:MAX_ITEMS],
        width=int(width),
        height=int(height),
        seed=int(order),
    )


def _rounded(draw, box, radius: int, *, fill: str, outline: str | None = None, width: int = 0):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def _arrow(draw, start: tuple[int, int], end: tuple[int, int], colour: str, width: int = 6) -> None:
    draw.line([start, end], fill=colour, width=width)
    x0, y0 = start
    x1, y1 = end
    if x1 >= x0:
        head = [(x1, y1), (x1 - 22, y1 - 14), (x1 - 22, y1 + 14)]
    else:
        head = [(x1, y1), (x1 + 22, y1 - 14), (x1 + 22, y1 + 14)]
    draw.polygon(head, fill=colour)


def _draw_concept(draw, spec: VisualSpec, palette: Mapping[str, str], font) -> None:
    """A central idea with supporting nodes around it."""

    width, height = spec.width, spec.height
    cx, cy = width // 2, height // 2
    radius = int(min(width, height) * 0.22)
    satellites = max(3, min(MAX_ITEMS, len(spec.items) or 3))
    for index in range(satellites):
        angle = (2 * 3.141592653589793 / satellites) * index - 1.5707963267948966
        x = cx + int(radius * 1.85 * math.cos(angle))
        y = cy + int(radius * 1.85 * math.sin(angle))
        draw.line([(cx, cy), (x, y)], fill=palette["line"], width=4)
        node = int(radius * 0.42)
        draw.ellipse([x - node, y - node, x + node, y + node], fill=palette["accent_soft"])
    draw.ellipse(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        fill=palette["accent"],
        outline=palette["background"],
        width=6,
    )


def _draw_sequence(draw, spec: VisualSpec, palette: Mapping[str, str], font) -> None:
    """Three to six steps left to right, joined by arrows."""

    width, height = spec.width, spec.height
    steps = max(3, min(MAX_ITEMS, len(spec.items) or 3))
    margin = int(width * 0.08)
    gap = int(width * 0.03)
    box_w = (width - 2 * margin - gap * (steps - 1)) // steps
    box_h = int(height * 0.34)
    top = (height - box_h) // 2
    for index in range(steps):
        left = margin + index * (box_w + gap)
        fill = palette["accent"] if index == 0 else palette["accent_soft"]
        _rounded(draw, [left, top, left + box_w, top + box_h], 18, fill=fill)
        if index < steps - 1:
            _arrow(
                draw,
                (left + box_w + 6, top + box_h // 2),
                (left + box_w + gap - 6, top + box_h // 2),
                palette["muted"],
                4,
            )


def _draw_comparison(draw, spec: VisualSpec, palette: Mapping[str, str], font) -> None:
    """Two columns divided by a rule, for contrasting ideas."""

    width, height = spec.width, spec.height
    margin = int(width * 0.08)
    top = int(height * 0.16)
    bottom = height - top
    _rounded(draw, [margin, top, width // 2 - 24, bottom], 20, fill=palette["accent_soft"])
    _rounded(
        draw,
        [width // 2 + 24, top, width - margin, bottom],
        20,
        fill=palette["background"],
        outline=palette["line"],
        width=4,
    )
    draw.line(
        [(width // 2, top + 20), (width // 2, bottom - 20)], fill=palette["line"], width=4
    )


def _draw_relationship(draw, spec: VisualSpec, palette: Mapping[str, str], font) -> None:
    """A node graph: one root, up to three children, connecting edges."""

    width, height = spec.width, spec.height
    root = (width // 2, int(height * 0.24))
    children = max(2, min(4, len(spec.items) or 3))
    span = width - 2 * int(width * 0.12)
    node = int(min(width, height) * 0.075)
    draw.ellipse(
        [root[0] - node, root[1] - node, root[0] + node, root[1] + node], fill=palette["accent"]
    )
    for index in range(children):
        x = int(width * 0.12) + span * (index + 1) // (children + 1)
        y = int(height * 0.72)
        draw.line([root, (x, y)], fill=palette["line"], width=5)
        draw.ellipse([x - node, y - node, x + node, y + node], fill=palette["accent_soft"])


def _draw_chart(draw, spec: VisualSpec, palette: Mapping[str, str], font) -> None:
    """A bar chart with a baseline; values are normalised, not labelled."""

    width, height = spec.width, spec.height
    margin = int(width * 0.1)
    baseline = int(height * 0.82)
    top = int(height * 0.18)
    bars = spec.values or tuple(1.0 for _ in range(max(3, len(spec.items) or 4)))
    bars = bars[:MAX_ITEMS]
    peak = max(bars) if max(bars) > 0 else 1.0
    slot = (width - 2 * margin) // max(1, len(bars))
    bar_w = int(slot * 0.52)
    draw.line([(margin, baseline), (width - margin, baseline)], fill=palette["line"], width=4)
    for index, value in enumerate(bars):
        bar_h = max(6, int((baseline - top) * (value / peak)))
        left = margin + index * slot + (slot - bar_w) // 2
        _rounded(
            draw,
            [left, baseline - bar_h, left + bar_w, baseline],
            10,
            fill=palette["accent"] if index % 2 == 0 else palette["accent_soft"],
        )


def _draw_summary(draw, spec: VisualSpec, palette: Mapping[str, str], font) -> None:
    """Stacked summary lines beside a marker column."""

    width, height = spec.width, spec.height
    margin = int(width * 0.1)
    rows = max(3, min(MAX_ITEMS, len(spec.items) or 4))
    row_h = int((height - 2 * int(height * 0.18)) / rows)
    top = int(height * 0.18)
    for index in range(rows):
        y = top + index * row_h
        marker = int(min(width, height) * 0.022)
        draw.ellipse(
            [margin, y + row_h // 2 - marker, margin + 2 * marker, y + row_h // 2 + marker],
            fill=palette["accent"],
        )
        line_top = y + row_h // 2 - 6
        _rounded(
            draw,
            [margin + 2 * marker + 26, line_top, width - margin, line_top + 12],
            6,
            fill=palette["line"],
        )


_DRAWERS = {
    "concept": _draw_concept,
    "sequence": _draw_sequence,
    "comparison": _draw_comparison,
    "relationship": _draw_relationship,
    "chart": _draw_chart,
    "summary": _draw_summary,
}


def render_scene(spec: VisualSpec) -> tuple[bytes, dict[str, Any]]:
    """Render one spec to PNG bytes plus the facts about what was drawn."""

    Image, ImageDraw, ImageFont = _pillow()
    palette = spec.palette
    image = Image.new("RGB", (spec.width, spec.height), palette["background"])
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=max(16, spec.height // 28))

    # A quiet frame so every diagram reads as one family.
    draw.rectangle(
        [16, 16, spec.width - 16, spec.height - 16], outline=palette["line"], width=3
    )
    _DRAWERS[spec.template](draw, spec, palette, font)

    labels_rendered = False
    title = _sanitize_label(spec.title)
    if _label_drawable(title):
        draw.text((int(spec.width * 0.08), int(spec.height * 0.07)), title, fill=palette["ink"], font=font)
        labels_rendered = True

    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    payload = buffer.getvalue()
    return payload, {
        "template": spec.template,
        "width": spec.width,
        "height": spec.height,
        "bytes": len(payload),
        "labels_rendered": labels_rendered,
        "shaping_available": shaping_available(),
        "provider": "local-abstract",
    }


def render_to_file(spec: VisualSpec, path, *, root) -> dict[str, Any]:
    """Render one spec into ``path``, refusing to leave ``root``.

    A scene image is written by the pipeline, not by the caller, so the path is
    checked against an explicit root rather than trusted.
    """

    from pathlib import Path

    destination = Path(path).resolve()
    allowed_root = Path(root).resolve()
    if allowed_root != destination and allowed_root not in destination.parents:
        raise VisualSpecError("A scene image must be written inside the lesson's asset directory.")
    payload, facts = render_scene(spec)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(payload)
    return {**facts, "path": str(destination)}


class LocalSceneIllustrator:
    """Adapts the renderer to the pipeline's ``Illustrator`` callable.

    The lesson runner asks for one illustration per scene in order and only
    passes a free-text prompt. That prompt is untrusted (it embeds narration),
    so it is used for nothing but a stable hash: the template comes from the
    scene's ``visual_direction`` and the order from the call sequence. The
    result is deterministic for a given lesson, which is what makes the
    pipeline testable.
    """

    provider_name = "local-abstract"
    provider_kind = "local"

    def __init__(self, scenes: Iterable[Mapping[str, Any]] = (), *, width: int = 1280, height: int = 720):
        self._directions: list[str] = [
            str(scene.get("visual_direction") or "") for scene in scenes
        ]
        self._ids: list[str] = [str(scene.get("scene_id") or "") for scene in scenes]
        self._width = width
        self._height = height
        self._index = 0
        self.rendered: list[dict[str, Any]] = []

    def reset(self) -> None:
        self._index = 0
        self.rendered.clear()

    async def __call__(self, prompt: str) -> tuple[bytes, str]:
        index = self._index
        self._index += 1
        scene_id = self._ids[index] if index < len(self._ids) and self._ids[index] else f"scene-{index + 1:02d}"
        direction = self._directions[index] if index < len(self._directions) else ""
        spec = spec_from_scene(
            scene_id=scene_id,
            direction=direction,
            order=index,
            width=self._width,
            height=self._height,
        )
        payload, facts = render_scene(spec)
        self.rendered.append({**facts, "scene_id": scene_id})
        return payload, "image/png"


def available() -> bool:
    """Whether this deployment can render local diagrams at all."""

    try:
        _pillow()
    except VisualRendererUnavailable:
        return False
    return True


def capabilities() -> dict[str, Any]:
    """A readiness-friendly description of the local renderer."""

    ok = available()
    return {
        "available": ok,
        "kind": "local",
        "provider": "local-abstract",
        "templates": list(TEMPLATES),
        "text_shaping": shaping_available() if ok else False,
        "network": False,
        "depicts_people": False,
    }


__all__ = [
    "DIRECTION_TEMPLATES",
    "MAX_ITEMS",
    "PALETTES",
    "TEMPLATES",
    "LocalSceneIllustrator",
    "VisualRendererUnavailable",
    "VisualSpec",
    "VisualSpecError",
    "available",
    "capabilities",
    "render_scene",
    "render_to_file",
    "shaping_available",
    "spec_from_scene",
]
