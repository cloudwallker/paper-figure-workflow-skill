"""Native, editable scientific relationship diagrams (SVG and Draw.io)."""

from __future__ import annotations

import math
from pathlib import Path

from lxml import etree as XML

from .graphics_support import canvas, check, element, finish, fmt, identifier, number, save_svg, text


def _boundary(node, toward):
    cx, cy = node["x"] + node["width"] / 2, node["y"] + node["height"] / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    factors = []
    if dx:
        factors.append((node["width"] / 2) / abs(dx))
    if dy:
        factors.append((node["height"] / 2) / abs(dy))
    factor = min(factors) if factors else 0
    return cx + dx * factor, cy + dy * factor


def _validated(spec):
    figure_id = identifier(spec.get("id", "diagram"))
    width = number(spec.get("width_mm", 160), "width_mm", positive=True)
    height = number(spec.get("height_mm", 90), "height_mm", positive=True)
    raw_nodes = spec.get("nodes", [])
    if not isinstance(raw_nodes, list) or not raw_nodes:
        raise ValueError("A diagram requires a nonempty node list")
    nodes, used_ids = [], {"relationships", "nodes", "pfw-arrow", "pfw-bar"}
    for index, raw in enumerate(raw_nodes):
        node_id = identifier(raw.get("id"), "node id")
        if node_id in used_ids:
            raise ValueError("Node/edge identifiers must be unique")
        used_ids.add(node_id)
        label = str(raw.get("label", "")).strip()
        if not label:
            raise ValueError("Every node requires a scientific label")
        step = max((width - 20) / len(raw_nodes), 1)
        node = {"id": node_id, "label": label,
                "x": number(raw.get("x", 10 + index * step), "node x", nonnegative=True),
                "y": number(raw.get("y", max(height / 2 - 7.5, 0)), "node y", nonnegative=True),
                "width": number(raw.get("width", min(35, step - 3)), "node width", positive=True),
                "height": number(raw.get("height", 15), "node height", positive=True)}
        if node["x"] + node["width"] > width or node["y"] + node["height"] > height:
            raise ValueError("Node geometry extends outside the physical canvas")
        nodes.append(node)
    node_ids = {node["id"] for node in nodes}
    forbidden = set()
    for relation in spec.get("forbidden_edges", []):
        if relation.get("source") not in node_ids or relation.get("target") not in node_ids:
            raise ValueError("Forbidden relationships must reference existing nodes")
        forbidden.add((relation["source"], relation["target"]))
    edges = []
    for raw in spec.get("edges", []):
        edge_id = identifier(raw.get("id"), "edge id")
        if edge_id in used_ids:
            raise ValueError("Node/edge identifiers must be unique")
        used_ids.add(edge_id)
        source, target = raw.get("source"), raw.get("target")
        if source not in node_ids or target not in node_ids:
            raise ValueError("Relationship references an absent node")
        if source == target:
            raise ValueError("Self-loop geometry requires an explicit specialist layout")
        if (source, target) in forbidden:
            raise ValueError("Relationship contradicts the locked forbidden-edge list")
        relation = str(raw.get("relation", "flow")).strip()
        if not relation:
            raise ValueError("Relationship type cannot be empty")
        arrowhead = raw.get("arrowhead", "bar" if relation == "inhibits" else "none" if relation == "association" else "arrow")
        if arrowhead not in {"arrow", "bar", "none"}:
            raise ValueError("Unsupported arrowhead")
        edges.append({"id": edge_id, "source": source, "target": target,
                      "relation": relation, "label": str(raw.get("label", "")), "arrowhead": arrowhead})
    source_ids = {node["id"] for node in nodes} | {edge["id"] for edge in edges}
    label_ids = {f"{node['id']}-label" for node in nodes} | {f"{edge['id']}-label" for edge in edges if edge["label"]}
    if source_ids & label_ids:
        raise ValueError("Source identifier collides with a generated label identifier")
    return figure_id, width, height, nodes, edges


def _drawio(spec, figure_id, width, height, nodes, edges, path, theme):
    mxfile = XML.Element("mxfile", host="paper-figure-workflow", compressed="false")
    diagram = XML.SubElement(mxfile, "diagram", id=figure_id, name=figure_id)
    model = XML.SubElement(diagram, "mxGraphModel", page="1", pageScale="1", pageWidth=fmt(width * 3.779527559), pageHeight=fmt(height * 3.779527559))
    root = XML.SubElement(model, "root")
    XML.SubElement(root, "mxCell", id="0")
    XML.SubElement(root, "mxCell", id="1", parent="0")
    scale = 3.779527559
    family = str(theme.get("font_family", "Arial"))
    for node in nodes:
        cell = XML.SubElement(root, "mxCell", id=node["id"], value=node["label"], parent="1", vertex="1",
                              style=f"rounded=1;whiteSpace=wrap;html=0;fillColor={theme.get('node_fill', '#eef3f8')};strokeColor={theme.get('stroke', '#243746')};fontFamily={family};fontSize=12;")
        XML.SubElement(cell, "mxGeometry", {"x": fmt(node["x"] * scale), "y": fmt(node["y"] * scale),
                                           "width": fmt(node["width"] * scale), "height": fmt(node["height"] * scale), "as": "geometry"})
    for edge in edges:
        arrow = {"arrow": "classic", "bar": "ERone", "none": "none"}[edge["arrowhead"]]
        spacing = fmt(2 * scale) if edge["arrowhead"] == "bar" else "0"
        cell = XML.SubElement(root, "mxCell", id=edge["id"], value=edge["label"], parent="1", edge="1",
                              source=edge["source"], target=edge["target"],
                              style=f"edgeStyle=none;html=0;endArrow={arrow};endFill=1;targetPerimeterSpacing={spacing};fontFamily={family};",
                              **{"data-relation": edge["relation"]})
        XML.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
    XML.ElementTree(mxfile).write(str(path), encoding="utf-8", xml_declaration=True, pretty_print=True)


def render_diagram(spec: dict, project_dir: Path, out_dir: Path, theme: dict | None = None) -> dict:
    from .io import resolve_output, write_json

    figure_id, width, height, nodes, edges = _validated(spec)
    theme = theme or {}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    root = canvas(width, height)
    root.set("data-figure-id", figure_id)
    defs = element(root, "defs")
    arrow = element(defs, "marker", id="pfw-arrow", markerWidth="8", markerHeight="8", refX="7", refY="4", orient="auto", markerUnits="strokeWidth", viewBox="0 0 8 8")
    element(arrow, "path", d="M 0 0 L 8 4 L 0 8 z", fill=theme.get("stroke", "#243746"))
    bar = element(defs, "marker", id="pfw-bar", markerWidth="8", markerHeight="8", refX="4", refY="4", orient="auto", markerUnits="strokeWidth", viewBox="0 0 8 8")
    element(bar, "path", d="M 4 0 L 4 8", fill="none", stroke=theme.get("stroke", "#243746"), stroke_width="1.3")
    lookup = {node["id"]: node for node in nodes}
    relationships = element(root, "g", id="relationships")
    for edge in edges:
        source, target = lookup[edge["source"]], lookup[edge["target"]]
        source_center = source["x"] + source["width"] / 2, source["y"] + source["height"] / 2
        target_center = target["x"] + target["width"] / 2, target["y"] + target["height"] / 2
        start, end = _boundary(source, target_center), _boundary(target, source_center)
        if edge["arrowhead"] == "bar":
            length = math.hypot(end[0] - start[0], end[1] - start[1])
            if length:
                offset = min(2, length / 3)
                end = end[0] - (end[0] - start[0]) / length * offset, end[1] - (end[1] - start[1]) / length * offset
        marker = None if edge["arrowhead"] == "none" else f"url(#pfw-{edge['arrowhead']})"
        element(relationships, "path", id=edge["id"], d=f"M {fmt(start[0])} {fmt(start[1])} L {fmt(end[0])} {fmt(end[1])}",
                fill="none", stroke=theme.get("stroke", "#243746"), stroke_width="0.45", marker_end=marker,
                data_source=edge["source"], data_target=edge["target"], data_relation=edge["relation"])
        if edge["label"]:
            text(relationships, edge["label"], (start[0] + end[0]) / 2, (start[1] + end[1]) / 2 - 2,
                 anchor="middle", size=theme.get("edge_font_size_mm", 2.6), family=theme.get("font_family", "Arial"), id=f"{edge['id']}-label")
    node_layer = element(root, "g", id="nodes")
    for node in nodes:
        group = element(node_layer, "g", id=node["id"], data_node_id=node["id"])
        element(group, "rect", x=fmt(node["x"]), y=fmt(node["y"]), width=fmt(node["width"]), height=fmt(node["height"]), rx="1.5",
                fill=theme.get("node_fill", "#eef3f8"), stroke=theme.get("stroke", "#243746"), stroke_width="0.35")
        lines = max(len(node["label"].splitlines()), 1)
        size = number(theme.get("font_size_mm", 3.2), "font_size_mm", positive=True)
        text(group, node["label"], node["x"] + node["width"] / 2, node["y"] + node["height"] / 2 + size * (0.3 - (lines - 1) * 0.6),
             size=size, family=theme.get("font_family", "Arial"), anchor="middle", id=f"{node['id']}-label", fill=theme.get("text_color", "#172b3a"))
    svg_path = resolve_output(out_dir, f"{figure_id}.svg")
    drawio_path = resolve_output(out_dir, f"{figure_id}.drawio")
    source_path = resolve_output(out_dir, f"{figure_id}.spec.json")
    save_svg(root, svg_path)
    _drawio(spec, figure_id, width, height, nodes, edges, drawio_path, theme)
    write_json(source_path, {**spec, "nodes": nodes, "edges": edges})
    metadata = {"figure_id": figure_id, "width_mm": width, "height_mm": height,
                "nodes": nodes, "edges": edges, "forbidden_edges": spec.get("forbidden_edges", []), "raster_layers": []}
    checks = [check("diagram_relationship_fidelity", "PASS", {"nodes": len(nodes), "edges": len(edges), "spec": str(source_path)}, "Locked node, direction, relation, forbidden-edge specification rendered without adding scientific relationships"),
              check("diagram_scientific_interpretation", "UNVERIFIED", "Requires source-linked author/agent scientific review", "Whether the locked relationships correctly represent the paper"),
              check("diagram_live_objects", "PASS", "SVG live text/geometry and uncompressed Draw.io objects", "Object-level editability"),
              check("diagram_visual_review", "UNVERIFIED", "Review final-size exported preview", "Actual text legibility, geometry intersections, and aesthetic quality")]
    return finish("diagram", spec, out_dir, svg_path, width, metadata, checks,
                  {"text": "live", "nodes": "independent SVG/Draw.io objects", "edges": "independent SVG/Draw.io objects", "raster_content": False}, [],
                  {"drawio": str(drawio_path), "spec": str(source_path)})
