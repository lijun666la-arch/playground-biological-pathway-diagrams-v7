# Pathway specification

## Derive the graph from evidence

Use only entities and assertions supported by the actual source. Create one ID per combination of identity, species, molecule type, state and location when the distinction affects the mechanism. Record the original wording plus displayed name and aliases. Use species-specific symbols and italicize gene symbols where applicable. Keep protein symbols upright. A gene, protein, member, family and complex may share a stem. Represent the level supported by the source and keep identities separate. For a redistribution or state change, use separate state nodes linked by the stated process. Keep structural and biological claims separate from layout decisions.

For each relation record source and target IDs, relation class, direction, a short justification, evidence scope and a locator. Mark observed colocalization or association as such. Preserve uncertainty when the paper shows correlation, indirect regulation, a proposed mechanism or a context-dependent result. Do not infer direction from order of mention. For conflicting evidence, use the case-supported conditions or show separately supported panels with explicit conditions. If direction cannot be determined, use a headless association if justified or document the unresolved relation outside the figure.

| Type | Meaning and geometry |
| --- | --- |
| `activation` | Positive directed regulation with filled triangle |
| `inhibition` | Negative directed regulation with perpendicular bar |
| `binding` | Undirected association with a simple line |
| `modification` | Directed state change with outlined diamond and a specific process label |
| `recruitment` | Directed recruitment with open chevron, labeled if ambiguous |
| `transport` | Directed relocation with a dashed line and triangle, explicit start and destination |
| `association` | Noncausal association with dotted line and no arrowhead |

The evidence field `certainty: "proposed"` adds visible “proposed” text on the edge and to its legend. Put effect size, units and conditions in the evidence if they are supplied. An effect-size design requires an explicit mapping and legend. The default theme uses nominal colors and provides no quantitative color scale.

## Plan before drawing

Order the main progression left-to-right or top-to-bottom and reserve lanes for parallel inputs and branches. Place binding partners near the interaction, keep a membrane-anchored node on the explicit boundary, and route translocations between explicit locations. Route feedback around the main chain with waypoints and discrete arrowheads. Break a dense mechanism into labeled panels when required or when the complete single panel cannot be read at final size. Move labels independently of routes to avoid intersections. Avoid crossings when possible. If one remains, make continuity obvious and verify it in the preview.

## Use the reusable SVG helper

`python3 scripts/pathway.py graph.json panel.svg` lays out explicitly positioned SVG shapes, editable text, compartments and routed edges. Study [the fictional example](../examples/pathway.json) for the JSON format. Version 1 input uses:

- `title`, optional `subtitle`, `width` and `height` in SVG pixels. Leave 72 px below the drawn area for the legend. Text is plain Unicode. Use `font_family` only after verifying availability if a required font differs from the default.
- `compartments` with `id`, `label`, `box: [x,y,w,h]` and `source`. Use `label_at: [x,y]` to offset a compartment label. Draw a membrane boundary using `membranes` with `id`, `label`, `points: [[x1,y1],[x2,y2]]` and `source`. Set a node's `membrane` when its box crosses that boundary.
- `nodes` with stable SVG-safe `id`, editable `label`, `kind` (`gene`, `protein`, `complex`, `molecule`, `cell`, `process`, `state`), `box`, `source`, optional `compartment` or `membrane`. Resolve unknown identities before drawing. Gene label style defaults to italic and can be overridden with `italic` when the naming convention requires it.
- `edges` with `id`, `from`, `to`, `type`, `source` and optional absolute `via` waypoints. Ports `from_port` and `to_port` can be `n`, `s`, `e` or `w`. Otherwise the nearest direction to the next/preceding waypoint is used. Edge label `label` takes a separate coordinate `label_at` when needed. Set `certainty` to `supported` or `proposed`. To route self-regulation, use two distinct ports and waypoints around the node.
- Every `source` has `file` and `locator`; add `version`, data row and interpretation as appropriate. The SVG embeds the input specification as provenance metadata and writes a visible legend from the actual relation classes. Supply a separate, up-to-date content map for the case, including any post-generation edits.

Groups are layers for compartments, membranes, edges, nodes and legend. Select IDs to link evidence. The helper validates identities, references, boundaries, placement and obvious overlapping node boxes. Assess scientific correctness and legibility against the actual source and rendered figure.
