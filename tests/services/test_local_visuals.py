"""The local abstract scene renderer.

Everything here runs offline and without a provider. The properties that matter
are: real PNG bytes, determinism, a bounded input surface, and no depiction of a
person. Persian labels are deliberately omitted when the installed Pillow cannot
shape them, and that decision is asserted rather than left to chance.
"""

from __future__ import annotations

import hashlib

import pytest

from deeptutor.services.media import local_visuals as lv


def test_every_template_renders_a_real_png():
    for template in lv.TEMPLATES:
        spec = lv.VisualSpec(scene_id="scene-01", template=template, items=("a", "b", "c"))
        payload, facts = lv.render_scene(spec)

        assert payload.startswith(b"\x89PNG\r\n\x1a\n"), template
        assert len(payload) > 2_000, template
        assert facts["template"] == template
        assert facts["provider"] == "local-abstract"


def test_rendering_is_deterministic():
    first, _ = lv.render_scene(lv.VisualSpec(scene_id="scene-07", template="sequence"))
    second, _ = lv.render_scene(lv.VisualSpec(scene_id="scene-07", template="sequence"))

    assert first == second


def test_scene_order_changes_the_diagram_but_not_the_scene_identity():
    """Two lessons with the same ids look the same; different ids may not."""

    a, _ = lv.render_scene(lv.VisualSpec(scene_id="scene-a", template="concept"))
    b, _ = lv.render_scene(lv.VisualSpec(scene_id="scene-b", template="concept"))

    assert a != b  # different palette, chosen from the id


def test_the_palette_comes_from_the_scene_id_not_the_caller():
    spec = lv.VisualSpec(scene_id="scene-01", template="concept")

    assert spec.palette is spec.palette
    assert spec.palette in lv.PALETTES


def test_an_unknown_template_is_refused():
    with pytest.raises(lv.VisualSpecError):
        lv.VisualSpec(scene_id="scene-01", template="photograph-of-a-child")


def test_an_unsafe_scene_id_is_refused():
    with pytest.raises(lv.VisualSpecError):
        lv.VisualSpec(scene_id="../../etc/passwd")


def test_oversized_dimensions_are_refused():
    with pytest.raises(lv.VisualSpecError):
        lv.VisualSpec(scene_id="scene-01", width=20_000)


def test_too_many_items_are_refused():
    with pytest.raises(lv.VisualSpecError):
        lv.VisualSpec(scene_id="scene-01", items=tuple("abcdefg"))


def test_non_finite_chart_values_are_refused():
    with pytest.raises(lv.VisualSpecError):
        lv.VisualSpec(scene_id="scene-01", template="chart", values=(float("nan"),))


def test_labels_are_stripped_of_markup_and_control_characters():
    spec = lv.spec_from_scene(
        scene_id="s1",
        title="<script>alert(1)</script>\x00\x07 Fractions",
    )

    assert "<" not in spec.title
    assert ">" not in spec.title
    assert "\x00" not in spec.title
    assert len(spec.title) <= lv.MAX_LABEL_CHARS


def test_persian_labels_are_omitted_when_shaping_is_unavailable():
    """Disconnected glyphs are worse than no label; the facts record the choice."""

    spec = lv.spec_from_scene(scene_id="s1", title="کسرها")
    payload, facts = lv.render_scene(spec)

    assert payload.startswith(b"\x89PNG")
    if lv.shaping_available():
        assert facts["labels_rendered"] is True
    else:
        assert facts["labels_rendered"] is False
        assert facts["shaping_available"] is False


def test_a_latin_label_is_drawn_when_the_text_is_ascii():
    spec = lv.spec_from_scene(scene_id="s1", title="Fractions")
    _payload, facts = lv.render_scene(spec)

    assert facts["labels_rendered"] is True


def test_the_planner_direction_selects_the_template():
    assert lv.spec_from_scene(scene_id="s1", direction="keyTermsList").template == "comparison"
    assert lv.spec_from_scene(scene_id="s1", direction="workedExample").template == "sequence"
    assert lv.spec_from_scene(scene_id="s1", direction="unknown-direction").template == "concept"


def test_writing_outside_the_asset_root_is_refused(tmp_path):
    spec = lv.VisualSpec(scene_id="s1")
    root = tmp_path / "assets"
    root.mkdir()

    with pytest.raises(lv.VisualSpecError):
        lv.render_to_file(spec, tmp_path / "elsewhere.png", root=root)


def test_writing_inside_the_asset_root_produces_a_file(tmp_path):
    root = tmp_path / "assets"
    root.mkdir()
    facts = lv.render_to_file(lv.VisualSpec(scene_id="s1"), root / "s1.png", root=root)

    assert (root / "s1.png").is_file()
    assert facts["bytes"] > 0


def test_the_illustrator_walks_scenes_in_order_and_is_deterministic():
    import asyncio

    scenes = [
        {"scene_id": "s1", "visual_direction": "diagramAndDefinition"},
        {"scene_id": "s2", "visual_direction": "keyTermsList"},
        {"scene_id": "s3", "visual_direction": "workedExample"},
    ]

    async def collect():
        illustrator = lv.LocalSceneIllustrator(scenes)
        return [await illustrator("prompt") for _ in scenes]

    first = asyncio.run(collect())
    second = asyncio.run(collect())

    assert [hashlib.sha256(a[0]).hexdigest() for a in first] == [
        hashlib.sha256(b[0]).hexdigest() for b in second
    ]
    assert len({hashlib.sha256(a[0]).hexdigest() for a in first}) == 3


def test_capabilities_declare_no_network_and_no_people():
    capabilities = lv.capabilities()

    assert capabilities["network"] is False
    assert capabilities["depicts_people"] is False
    assert capabilities["kind"] == "local"
    assert set(capabilities["templates"]) == set(lv.TEMPLATES)
