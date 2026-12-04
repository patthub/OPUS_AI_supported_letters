"""Render sieci współwystąpień przez SciGraphs, bez okna Blendera.

    python3 export_comentions.py
    blender -b --python render_comentions.py -- [wyjście.png] [kolor]

`kolor` to atrybut węzła: kind (domyślnie), letters, first_year.
Zapisuje też comentions.blend, żeby dało się dalej kręcić w oknie, oraz site/net3d.json:
układ 3D policzony tutaj, który serwis obraca na własnej kanwie.
"""
import json
import xml.etree.ElementTree as ET
import pathlib
import sys

import bpy
import addon_utils

HERE = pathlib.Path(__file__).resolve().parent
args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = pathlib.Path(args[0]) if args else HERE / "comentions.png"
COLOR = args[1] if len(args) > 1 else "kind"

addon_utils.enable("bl_ext.blender_org.scigraphs", default_set=True)
sg = sys.modules["bl_ext.blender_org.scigraphs"]
from importlib import import_module
graphs = import_module(sg.__name__ + ".api.graphs")
render = import_module(sg.__name__ + ".api.render")

graphs.clear_scene(keep_anchor=False)
scene = bpy.context.scene
props = scene.scigraphs
props.filepath = str(HERE / "comentions.gexf")
props.auto_layout_on_import = False
bpy.ops.scigraphs.load_columns()
bpy.ops.scigraphs.create_graph()
obj = next(o for o in scene.objects if o.type == 'MESH' and "num_nodes" in o)
graphs.activate(obj)

props.node_attr_filepath = str(HERE / "comentions_nodes.tsv")
props.node_attr_has_header = True
bpy.ops.scigraphs.import_node_attributes()

# LinLog rozsuwa klastry, waga = siła Newmana z eksportu
props.layout_algorithm = 'FORCEATLAS2'
for key, value in dict(fa2_lin_log_mode=True, fa2_edge_weight_influence=1.0,
                       fa2_gravity=1.0, fa2_scaling_ratio=2.0).items():
    if hasattr(props, key):
        setattr(props, key, value)
bpy.ops.scigraphs.apply_layout(algorithm='FORCEATLAS2', iterations=1000)



def dump_for_site(obj, path):
    """Pozycje z Blendera + etykiety i liczniki z GEXF -> jeden mały JSON dla serwisu."""
    ns = {"g": "http://gexf.net/1.3"}
    root = ET.parse(HERE / "comentions.gexf").getroot()
    att = lambda el: {a.get("for"): a.get("value") for a in el.iterfind(".//g:attvalue", ns)}
    ids = obj["nodes_data"].split(",")
    co = [v.co for v in obj.data.vertices]
    c = [sum(p[i] for p in co) / len(co) for i in range(3)]
    r = max(sum((p[i] - c[i]) ** 2 for i in range(3)) ** .5 for p in co)
    xyz = {n: [round((p[i] - c[i]) / r, 3) for i in range(3)] for n, p in zip(ids, co)}
    nodes, index = [], {}
    for el in root.iterfind(".//g:node", ns):
        a = att(el)
        index[el.get("id")] = len(nodes)
        nodes.append(dict(id=el.get("id"), label=el.get("label"), kind=a["kind"],
                          n=int(a["letters"]), ids=a["letter_ids"].split(), y0=int(a["first_year"]), y1=int(a["last_year"]),
                          p=xyz[el.get("id")]))
    edges = [[index[e.get("source")], index[e.get("target")], int(att(e)["letters"])]
             for e in root.iterfind(".//g:edge", ns)]
    path.write_text(json.dumps(dict(nodes=nodes, edges=edges), ensure_ascii=False,
                               separators=(",", ":")), encoding="utf-8")
    print(f"  site json            {len(nodes)} węzłów, {len(edges)} krawędzi -> {path}")


dump_for_site(obj, HERE / "site" / "net3d.json")
scene.scigraphs_display_engine = 'GEOMETRY_NODES'
viz = scene.scigraphs_viz
viz.node_scale_attribute = 'letters'
graphs.visualize(obj)
render.eevee(obj, str(OUT), resolution=(2000, 1500), samples=64, look='paper',
             color_attribute=COLOR, colormap='viridis')
graphs.save_blend(HERE / "comentions.blend")
print(graphs.summary(obj))
