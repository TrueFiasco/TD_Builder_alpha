"""
§6.6 Recipes / Patterns / Guides — the goal-shaped how-to layer (howto 0 -> up).

Two sources:
  * AUTHORED recipe_chunks — a curated set of canonical TD techniques, each an
    ordered operator chain + load-bearing params with type-traps + a hydrate
    pointer. These are publicly-known build patterns (no licensing concern) and
    are grounded in real operator names from the Identity registry. They are the
    primary answer to intent queries ("make trails", "raymarch an SDF").
  * REAL pattern_chunks — the validated workflows in td_network_patterns.yaml
    (typical_chain + key_parameters + confidence/validated), normalized to a
    searchable pattern chunk.

Chunk type ∈ {recipe, pattern} — both in the harness's howto-relevant set.
These chunks assert NO operator identity field, so they stay clean through the
name-integrity gate.
"""
from __future__ import annotations

import yaml

import common as C

# --- AUTHORED canonical recipes (one per major intent; tokens chosen to match
#     real goal-shaped queries). Grounded in canonical operator names. ---
RECIPES = [
    {
        "id": "raymarch_sdf",
        "title": "Raymarch a signed-distance field (SDF) in a GLSL TOP",
        "text": "RECIPE — Raymarch an SDF in a GLSL TOP. Write a fragment shader that ray marches a "
                "signed distance field: per pixel (vUV) march a ray, evaluate the SDF (sphere/box "
                "distance functions), step until a hit, then shade by the surface normal (the gradient "
                "of the SDF). Chain: GLSL TOP (the raymarcher) -> Null TOP. Type-trap: a GLSL TOP does "
                "NOT auto-declare Vectors-page uniforms — declare scalar uniforms explicitly (uniform "
                "float uTime;). Use a Constant CHOP / parameter to feed camera + time uniforms. "
                "Keywords: raymarch, ray march, signed distance, sdf, distance field, ray marching.",
        "ops": ["GLSL TOP", "Null TOP"],
        "hydrate": "Write_a_GLSL_TOP",
    },
    {
        "id": "feedback_trails",
        "title": "Feedback trails that fade over time",
        "text": "RECIPE — Make feedback trails that fade over time. Loop: source TOP -> Composite TOP "
                "-> Feedback TOP -> Level TOP (opacity < 1 to fade) -> back into Composite input 2. "
                "The Feedback TOP needs a real WIRE input, not just its .top parameter. Level opacity "
                "0.90-0.97 sets trail decay; Composite operand='over' (a STRING; 'add' blows out); set "
                "format=rgba16float on every TOP in the loop. Keywords: feedback trail, trails, fade "
                "loop, motion trails, decay.",
        "ops": ["Feedback TOP", "Composite TOP", "Level TOP"],
        "hydrate": "find_operator_examples('feedbackTOP_Class')",
    },
    {
        "id": "gpu_particles_pops",
        "title": "GPU particle system / swarm with POPs",
        "text": "RECIPE — Build a GPU particle system (swarm) with POPs. Use a ping-pong Feedback POP "
                "(or GLSL POP) that updates per-particle position+velocity on the GPU each frame, seeded "
                "from a Point Generator / SOP-to-POP, then render the points with a Geometry COMP "
                "(instancing) or a POP-to-TOP. Drive the sim with the Feedback POP's two pulses: "
                "initializepulse (Initialize), then startpulse (Start). play is a toggle (on runs the "
                "loop, off pauses it): set it, do not pulse it. A new Feedback POP already runs; the "
                "pulses reset and restart it. Keywords: gpu "
                "particle, particle system, particle swarm, swarm, boids, flocking, gpu particles.",
        "ops": ["Feedback POP", "GLSL POP", "Geometry COMP"],
        "hydrate": "find_operator_examples('feedbackPOP_Class')",
    },
    {
        "id": "audio_reactive",
        "title": "Audio-reactive visuals driven by music",
        "text": "RECIPE — Create audio-reactive visuals driven by music. Chain: Audio Device In CHOP "
                "(live) or Audio File In CHOP (file) -> Analyze CHOP (RMS Power) and/or Audio Spectrum "
                "CHOP (frequency bands) -> Math/Lag CHOP to smooth -> reference the channel in target "
                "parameter expressions. Beat detection via Beat CHOP. Keywords: audio-reactive, audio "
                "reactive, music reactive, beat, spectrum, rms, sound responsive visuals.",
        "ops": ["Audio Device In CHOP", "Analyze CHOP", "Audio Spectrum CHOP", "Math CHOP"],
        "hydrate": "get_network_patterns('audio_reactive_visuals')",
    },
    {
        "id": "instance_geo_from_chop",
        "title": "Instance geometry from CHOP channel data",
        "text": "RECIPE — Instance geometry from CHOP channel data. Build a CHOP whose samples are the "
                "per-instance transforms (Constant/Pattern/Noise CHOP -> Merge/Join -> Null CHOP), then "
                "on the Geometry COMP set instancing=on, instanceop=<null CHOP>, and map "
                "instancetx/instancety/instancetz (and rotate/scale) to the channel names. Keywords: "
                "instance, instancing, instance geometry, per-instance, scatter, clone.",
        "ops": ["Geometry COMP", "Constant CHOP", "Null CHOP"],
        "hydrate": "get_network_patterns('instancing_workflow')",
    },
    {
        "id": "projection_mapping",
        "title": "Projection mapping onto a 3D surface",
        "text": "RECIPE — Set up projection mapping onto a 3D surface. Render the content with a Camera "
                "COMP + Render TOP matched to the projector, then warp/align with the kantanMapper "
                "palette component or a Corner Pin (cornerPinTOP/cornerPinSOP). Calibrate the camera to "
                "the real projector frustum. Keywords: projection map, projection mapping, mapping, "
                "projector, warp, calibration, kantan.",
        "ops": ["Camera COMP", "Render TOP"],
        "hydrate": "Palette:kantanMapper",
    },
    {
        "id": "glsl_material_pbr",
        "title": "Write a GLSL Material with PBR lighting",
        "text": "RECIPE — Write a GLSL Material (GLSL MAT) with PBR lighting. Assign a GLSL MAT to a "
                "Geometry COMP and implement physically based rendering in its pixel shader from "
                "base colour, metallic, roughness and normal: add up TDLightingPBR() over the lights "
                "(loop to TD_NUM_LIGHTS) and TDEnvLightingPBR() over the environment lights (loop to "
                "TD_NUM_ENV_LIGHTS). The camera position is uTDMats[i].camInverse[3].xyz. Declare "
                "every Vectors-page uniform and Samplers-page sampler in the shader. Feed lights via "
                "Light COMPs and Environment Light COMPs; with none it renders black. "
                "Keywords: glsl material, glsl mat, pbr, "
                "physically based rendering, lighting, shading, metallic roughness.",
        "ops": ["GLSL MAT", "Geometry COMP", "Light COMP", "Environment Light COMP"],  # ticket 44 F24, F25
        "hydrate": "Write_a_GLSL_Material",
    },
    {
        "id": "optimize_network",
        "title": "Optimize a slow network for performance",
        "text": "RECIPE — Optimize a slow network for better performance. Lower TOP resolution and use "
                "16-bit float instead of 32-bit; minimize per-frame cooking (Null/Cache, selective "
                "cooking, Time Slice); prefer GPU instancing over many copies; collapse redundant TOP "
                "chains; watch the Performance Monitor + probe with the cook-time profiler. Keywords: "
                "optimize, optimise, performance, faster, slow network, fps, cook time, speed up.",
        "ops": ["Cache TOP", "Null TOP"],
        "hydrate": "Optimize",
    },
    {
        "id": "displacement_feedback",
        "title": "Displacement feedback effect",
        "text": "RECIPE — Create a displacement feedback effect. Drive a Displace TOP (or a GLSL TOP "
                "sampling an offset map) with a Feedback TOP loop so each frame displaces the previous "
                "one, building flowing distortion. Keep the loop at rgba16float and clamp the "
                "displacement amount. Keywords: displace, displacement, displacement map, warp, "
                "distortion feedback, flow.",
        "ops": ["Displace TOP", "Feedback TOP"],
        "hydrate": "find_operator_examples('displaceTOP_Class')",
    },
    {
        "id": "render_to_movie",
        "title": "Render a 3D scene out to a movie file",
        "text": "RECIPE — Render a 3D scene out to a movie file. Chain: Geometry COMP + Camera COMP + "
                "Light COMP -> Render TOP -> Movie File Out TOP. On the Movie File Out TOP set the file "
                "path + codec and toggle Record to write/export the output to disk. Keywords: render to "
                "movie, export movie, movie file out, record the output, export video, write mp4.",
        "ops": ["Render TOP", "Movie File Out TOP"],
        "hydrate": "find_operator_examples('moviefileoutTOP_Class')",
    },
    {
        "id": "lfo_drive_param",
        "title": "Drive a parameter with an LFO oscillator",
        "text": "RECIPE — Drive a parameter with an LFO oscillator. Add an LFO CHOP (set type + "
                "frequency + amplitude) -> Null CHOP, then bind the target parameter to it with an "
                "expression like op('null1')['chan1'] (or export the channel). Keywords: lfo, "
                "oscillator, sine wave, modulate parameter, animate parameter, periodic.",
        "ops": ["LFO CHOP", "Null CHOP"],
        "hydrate": "find_operator_examples('lfoCHOP_Class')",
    },
    {
        # Ticket 25's salvaged speed line (ticket 133, item 7), from the Speed CHOP's
        # own KB record: a rate in, a running total out, added up on every frame it cooks.
        "id": "speed_control_smooth",
        "title": "A speed control that changes smoothly (Speed CHOP)",
        "text": "RECIPE — A speed control that changes smoothly. Time multiplied by a speed "
                "(absTime.seconds * speed in an expression, uTime * uSpeed in a shader) jumps "
                "the moment the speed changes, because the whole product is worked out again "
                "from the start. Add the speed up instead: a Speed CHOP turns a rate (units "
                "per second) into a running total, adding it on every frame it cooks, so a new "
                "speed only changes how fast the value moves on from where it is. Give it the "
                "speed as a channel (a Constant CHOP or a slider's channel), or with no input "
                "set its Speed parameter (speed). Bind the target parameter to it "
                "(op('speed1')[0], or a Null CHOP after it); in a GLSL TOP send it as a uniform "
                "(vec0name uPhase, vec0valuex op('speed1')[0]) and use uPhase where "
                "uTime * uSpeed was. Set Limit Type (limittype) to loop with Minimum 0 and "
                "Maximum one cycle (1, or 6.2832 in radians) so the value stays small: a value "
                "that grows very large starts to step. Reset Pulse (resetpulse) sets it back "
                "to the Reset Value. Keywords: speed control, smooth speed change, phase, "
                "integrate speed, time times speed jumps, uTime uSpeed, animation speed.",
        "ops": ["Speed CHOP", "Constant CHOP", "Null CHOP", "GLSL TOP"],
        "hydrate": "find_operator_examples('speedCHOP_Class')",
    },
    {
        "id": "blend_modes_composite",
        "title": "Composite layers using blend modes",
        "text": "RECIPE — Composite layers using different blend modes. Stack layers with a Composite "
                "TOP (or Over/Add/Multiply TOP); the Composite operand menu selects the blend mode "
                "(over, add, multiply, screen, difference). operand is a STRING menu code. Keywords: "
                "blend mode, blending, compositing, composite layers, over add multiply screen, layer.",
        "ops": ["Composite TOP", "Over TOP"],
        "hydrate": "find_parameter_usage('compositeTOP_Class', 'operand')",
    },
    # --- ticket 05: how operators fit together, checked against the KB or live on
    # 2025.33550. "C4 n" is the row of the check; "33550 only" was seen on that build alone. ---
    {   # C4 4 and ticket 44 F9, 33550 only
        "id": "render_pop_in_geometry",
        "title": "Render a POP in a Geometry COMP",
        "text": "RECIPE — Render a POP in a Geometry COMP. Chain, inside the Geometry COMP: POPs -> "
                "Null POP (the output); outside: Camera COMP + Geometry COMP -> Render TOP. The "
                "output POP needs its render flag on (the display flag is optional). POPs made by "
                "script start with render and display off, so set op('geo1/null1').render = True "
                "or the render stays empty with no error. A material inside the component is "
                "referenced as material='./mat'; a bare 'mat' finds nothing. There is no Material "
                "POP: a POP takes its material from the Geometry COMP. Keywords: render pop, "
                "pop geometry, empty render, black render, nothing shows, render flag, material "
                "inside geometry.",
        "ops": ["Geometry COMP", "Null POP", "Render TOP", "Camera COMP"],
        "hydrate": "get_operator_info('Geometry COMP')",
    },
    {   # C4 32
        "id": "instance_from_pop",
        "title": "Instance geometry straight from a POP",
        "text": "RECIPE — Instance geometry straight from a POP, one copy per point. Chain: POP -> "
                "Null POP -> Geometry COMP (instancing). On the Geometry COMP turn instancing on, "
                "point instanceop at the Null POP and set instancetx='P(0)', instancety='P(1)', "
                "instancetz='P(2)'. No POP to CHOP is needed. Keywords: instance pop, instancing "
                "from points, copies on points, instance per point, scatter on a grid.",
        "ops": ["Geometry COMP", "Null POP"],
        "hydrate": "get_operator_info('Geometry COMP')",
    },
    {   # C4 31
        "id": "component_inputs",
        "title": "Give a component inputs, with a built-in default",
        "text": "RECIPE — Give a component inputs, with a built-in default. A component has no input "
                "connectors until an In operator (In TOP, In CHOP, In POP, In SOP, In DAT, In MAT) "
                "exists inside it. With several, connectorder sets the order of the connectors, then "
                "the name. A source wired into the In operator's own input is used when nothing is "
                "wired from outside: that is the default. Keywords: component input, input "
                "connector, base comp input, reorder inputs, fallback input, default input, cannot "
                "wire into component.",
        "ops": ["In TOP", "In CHOP", "In POP", "In SOP", "In DAT", "In MAT", "Base COMP"],
        "hydrate": "get_operator_info('In TOP')",
    },
    {   # C4 12, 33550 only
        "id": "feedback_loop_3d",
        "title": "Feedback loop on a 3D texture",
        "text": "RECIPE — Feedback loop on a 3D texture (volume simulation). Chain: 3D source TOP -> "
                "Feedback TOP -> GLSL TOP or GLSL Multi TOP reading sTD3DInputs[0] -> Null TOP, with "
                "the Feedback TOP's Target TOP (top) set to the end of the loop. A Feedback TOP with "
                "nothing wired in outputs 2D, and the 3D shader after it fails to compile "
                "('sTD3DInputs' : undeclared identifier). Wire the 3D source into the Feedback TOP: "
                "it then stays 3D even before its target is set. Keywords: 3d feedback, 3d texture, "
                "volume, voxel, reaction diffusion 3d, fluid.",
        "ops": ["Feedback TOP", "GLSL TOP", "GLSL Multi TOP", "Null TOP"],
        "hydrate": "get_operator_info('Feedback TOP')",
    },
    {   # C4 8
        "id": "glsl_mat_one_dat",
        "title": "Write a GLSL Material in one DAT",
        "text": "RECIPE — Write a GLSL Material in one DAT, vertex and pixel shader together. Put both "
                "shaders in one Text DAT, guard each stage with #ifdef TD_VERTEX_SHADER ... #endif "
                "and #ifdef TD_PIXEL_SHADER ... #endif, and point both vdat and pdat of the GLSL MAT "
                "at that DAT. Keywords: glsl mat single dat, one shader file, combined vertex and "
                "pixel shader, shader stages.",
        "ops": ["GLSL MAT", "Text DAT"],
        "hydrate": "Write_a_GLSL_Material",
    },
    {   # C4 5
        "id": "pop_motion_math_combine",
        "title": "Move POP points without a shader (Math Combine POP)",
        "text": "RECIPE — Move POP points without a shader, with a Math Combine POP. Its Combine "
                "blocks are enough for a floor bounce, a respawn or a velocity step: comb0oper='abs' "
                "on the height P(1) folds points back above the floor, 'sign' tells which side they "
                "are on, 'ifelse' gives A if C else B (respawn), and the built-in _StepSeconds is the "
                "time step. Each block takes comb0scopea, comb0scopeb and comb0scopec and writes to "
                "comb0result. Keywords: pop motion, bounce, floor, respawn, velocity, integrate, no "
                "glsl.",
        "ops": ["Math Combine POP"],
        "hydrate": "get_operator_info('Math Combine POP')",
    },
    # --- tickets 42 to 47: seen live on 2025.33550 alone unless the KB already said it.
    # "T42 F4" is a ticket's evidence row. ---
    {   # T42 F4, F11, F12, F14, F15, F17
        "id": "instance_sources",
        "title": "What can drive instancing, and its field names",
        "text": "RECIPE — What can drive instancing, and its field names. instanceop on the Geometry "
                "COMP takes a CHOP (an instance per sample, fields are channel names), a Table DAT "
                "(per data row, header words), a TOP (per pixel, r g b a), a SOP or a POP (per "
                "point, 'P(0)' 'P(1)' 'P(2)', 'N(0)'; tx is not a field there). Instances are "
                "numbered in data order from 0. instancetop, instancerop, instancesop and "
                "instancepop give the translate, rotate, scale and pivot fields a source of their "
                "own; in the default count mode all sources must then have the same length. A "
                "Pattern CHOP is the generator for instance data: a new LFO CHOP gives one sample. "
                "Keywords: instance source, "
                "instance attribute could not be found, instances at origin, only one instance, "
                "instance from table, instance from sop, instance from texture.",
        "ops": ["Geometry COMP", "Pattern CHOP", "LFO CHOP", "Table DAT"],
        "hydrate": "get_parameter_detail('Geometry COMP', 'instancetx')",
    },
    {   # T42 F16
        "id": "instance_from_top",
        "title": "Drive instances from a TOP",
        "text": "RECIPE — Drive instances from a TOP, one instance per pixel. Chain: position TOP -> "
                "Geometry COMP (instanceop), with r g b as the translate fields. Keep every TOP of "
                "the chain at format='rgba32float'. An 8-bit TOP clamps to 0 to 1 and rounds, so "
                "negative positions all land on 0, with no warning. A CHOP to TOP is 32-bit float "
                "by default. Keywords: instance from texture, gpu instancing, position map, "
                "instances clamped, instances in one quadrant, negative positions lost.",
        "ops": ["Geometry COMP", "CHOP to TOP"],
        "hydrate": "get_operator_info('CHOP to TOP')",
    },
    {   # T42 F19
        "id": "instance_textures",
        "title": "Give each instance its own texture",
        "text": "RECIPE — Give each instance its own texture. On the Geometry COMP list the TOPs in "
                "instancetexs (several names or a pattern) and set instancetexindex to the field "
                "that holds each instance's index, 0 for the first TOP. A plain Constant MAT shows "
                "them with no colour map set. Keywords: per-instance texture, different image per "
                "instance, texture array, photo wall, image grid.",
        "ops": ["Geometry COMP", "Constant MAT"],
        "hydrate": "get_parameter_detail('Geometry COMP', 'instancetexs')",
    },
    {   # T42 F12, F20
        "id": "instance_custom_data_glsl",
        "title": "Send custom per-instance data to a GLSL Material",
        "text": "RECIPE — Send custom per-instance data to a GLSL Material. On the Geometry COMP's "
                "Instance 3 page instance0customx, instance0customy, instance0customz and "
                "instance0customw name the fields, read from instance0customop or, when that is "
                "empty, from instanceop. The GLSL MAT reads them as a vec4 with "
                "TDInstanceCustomAttrib0() (1, 2, 3 for further blocks); a component left blank "
                "reads 0. TDInstanceID() is the instance's number in data order. Keywords: custom "
                "instance attribute, per-instance colour, per-instance value in shader, instance id.",
        "ops": ["Geometry COMP", "GLSL MAT"],
        "hydrate": "Write_a_GLSL_Material",
    },
    {   # T43 F13, F15, F16, F18, F19, F22
        "id": "particle_pop_system",
        "title": "Particle system with a Particle POP",
        "text": "RECIPE — Particle system with a Particle POP. Chain: emitter POP -> Particle POP -> "
                "force POPs (Force Radial POP) -> Null POP, with the Particle POP's targetpop set "
                "to that Null POP by its bare name. Emitter points are start positions; birthrate "
                "is per second by default and maxparticles caps the count silently. A Force Radial "
                "POP pushes outward as made; its global force and wind need globforcemult and windspeedmult "
                "above 0. An Attribute POP in the loop warns every frame unless "
                "notificationifexists='ignore'. The "
                "loop moves only while something cooks the Null each frame, such as a viewed "
                "render. Keywords: particles, emitter, gravity, wind, particle loop, particles do "
                "not move.",
        "ops": ["Particle POP", "Force Radial POP", "Attribute POP", "Null POP"],
        "hydrate": "get_operator_info('Particle POP')",
    },
    {   # T43 F17, F18, F20, F21
        "id": "feedback_pop_loop",
        "title": "Move points step by step with a Feedback POP loop",
        "text": "RECIPE — Move points step by step with a Feedback POP loop. Chain: start POP -> "
                "Feedback POP -> Transform POP (or any change) -> Null POP, with the Feedback POP's "
                "targetpop set to that Null POP. The input is the start state; a Transform POP "
                "moving 0.01 in y moves the points 0.01 per frame. It runs as soon as it is made; "
                "initializepulse goes back to the input and waits for startpulse. It steps only in "
                "frames in which something cooks the Null. Keywords: feedback pop, simulation loop, "
                "accumulate, integrate positions, feedback does nothing, loop stands still.",
        "ops": ["Feedback POP", "Transform POP", "Null POP"],
        "hydrate": "get_operator_info('Feedback POP')",
    },
    {   # T43 F3, F4, F5, F6
        "id": "render_pop_points",
        "title": "Render the points of a POP",
        "text": "RECIPE — Render the points of a POP. Only primitives are drawn: points without any "
                "draw nothing, with no error. A Grid POP needs surftype='points' (with 'none' it "
                "has points and no primitives); a new Point Generator POP has a point primitive "
                "per point. A Constant MAT draws them at a fixed size and multiplies by the POP's "
                "Color attribute. For a size use a Point Sprite MAT: pointsize, or a PointScale "
                "attribute per point. Keywords: point cloud, draw points, points invisible, point "
                "size, point sprite, dots.",
        "ops": ["Grid POP", "Point Generator POP", "Constant MAT", "Point Sprite MAT", "Geometry COMP"],
        "hydrate": "get_operator_info('Point Sprite MAT')",
    },
    {   # T44 F1, F2, F3, F4, F10
        "id": "lit_pbr_scene",
        "title": "Light a scene with PBR materials",
        "text": "RECIPE — Light a scene with PBR materials. Chain: Geometry COMP with a PBR MAT + "
                "Camera COMP + Light COMP + Environment Light COMP -> Render TOP. Give the "
                "Environment Light COMP a TOP in envlightmap; without a map it adds nothing. Set "
                "metallic to 0 for anything that is not metal: at the default 1 a point light alone "
                "gives almost black (0.08 grey against 0.30). Even at metallic 0 a PBR MAT is about "
                "a third as bright as a Phong MAT under the same light, so raise the light's dimmer "
                "or add the environment light. A point light does not fade with distance as made. "
                "Keywords: pbr lighting, pbr too dark, metal looks black, environment light, "
                "hdri, reflections.",
        "ops": ["Geometry COMP", "PBR MAT", "Light COMP", "Environment Light COMP", "Camera COMP",
                "Render TOP"],
        "hydrate": "get_operator_info('PBR MAT')",
    },
    {   # T44 F1, F5, F7, F10, F11, F14, F17; T43 F4; C4 4
        "id": "black_render_causes",
        "title": "Black or empty render: what to check",
        "text": "RECIPE — Black or empty render: what to check, as most of these give no warning. "
                "1. No light: a Phong MAT or PBR MAT is black, a Constant MAT and a PBR MAT's emit "
                "colour still show. 2. PBR MAT at metallic 1 with no environment map: almost black. "
                "3. Environment Light COMP with an empty envlightmap: no light. 4. Render flag off "
                "on the output operator inside the Geometry COMP. 5. A POP with points and no "
                "primitives. 6. A PBR MAT's normalmap on geometry without tangents: the Render TOP warns. 7. A "
                "Depth MAT drawn first cuts a hole. A missing material is not a cause: a built-in "
                "one is used. Keywords: black render, render is black, empty render, nothing "
                "renders, dark scene, invisible geometry.",
        "ops": ["Render TOP", "Geometry COMP", "PBR MAT", "Phong MAT", "Constant MAT", "Light COMP",
                "Environment Light COMP", "Depth MAT"],
        "hydrate": "get_operator_info('Render TOP')",
    },
    {   # T44 F12, F13, F14, F27
        "id": "texture_a_pop",
        "title": "Put a texture on a POP",
        "text": "RECIPE — Put a texture on a POP. A POP with Tex as a point attribute (a new Grid "
                "POP) takes the colormap of a Constant MAT or the basecolormap of a PBR MAT as it "
                "is: Tex need not move to the vertices and no tangents are needed. Only a normalmap "
                "needs tangents: put a Normal POP with tang='alwayscompute' before the output, or "
                "the Render TOP warns and the shading is wrong. In a GLSL MAT declare Tex on the "
                "Attributes page and read TDTexAttrib_Tex(0), not TDTexCoord(0). Keywords: texture pop, uv, texture "
                "coordinates, colour map on pop, normal map on pop, tangents.",
        "ops": ["Grid POP", "Normal POP", "Constant MAT", "PBR MAT", "GLSL MAT", "Render TOP"],
        "hydrate": "get_operator_info('Grid POP')",
    },
    {   # T44 F16
        "id": "additive_blending",
        "title": "Additive blending on a material",
        "text": "RECIPE — Additive blending on a material (glow, light beams, sparks). On the MAT "
                "turn blending on and set destblend='one'; srcblend is already 'one'. Red over "
                "green then gives yellow. The defaults, srcblend='one' and destblend='omsa', are "
                "the ordinary over with premultiplied alpha. Keywords: additive, add blend, glow "
                "particles, transparent material, blend mode material.",
        "ops": ["Constant MAT"],
        "hydrate": "get_parameter_detail('Constant MAT', 'destblend')",
    },
    {   # T44 F21
        "id": "cast_shadows",
        "title": "Cast shadows in a Render TOP",
        "text": "RECIPE — Cast shadows in a Render TOP. On the Light COMP set shadowtype='hard2d' "
                "and put a lit material such as a Phong MAT on the ground. Nothing else "
                "is needed: shadowcasters is '*', so every Geometry COMP casts. Keywords: shadow, "
                "shadow map, hard shadow, soft shadow, ground shadow.",
        "ops": ["Light COMP", "Geometry COMP", "Phong MAT", "Render TOP"],
        "hydrate": "get_parameter_detail('Light COMP', 'shadowtype')",
    },
    {   # T45 F22, F23
        "id": "timed_sequence_table",
        "title": "A timed sequence from a table",
        "text": "RECIPE — A timed sequence from a table. Chain: Table DAT -> Timer CHOP (segdat). The "
                "first row names the columns (length, delay and your own), then one row per segment, "
                "in the units of segunits. With segmethod='serial' each segment runs its delay, "
                "then its length. Put the names of your number columns in channelcolumns: each "
                "becomes a channel that steps to the row's value. onSegmentEnter runs at the start "
                "of a segment's delay, onTimerPulse at the end of that delay; at a boundary the "
                "order is onCycle, "
                "onSegmentExit, onSegmentEnter, and segment_pulse is 1 for one frame. Keywords: cue "
                "list, sequence, timeline from table, show control, steps, scenes, segments.",
        "ops": ["Table DAT", "Timer CHOP"],
        "hydrate": "get_operator_info('Timer CHOP')",
    },
    {   # T46 F3, F5, F10, F22, F24, F25
        "id": "extension_component",
        "title": "A component driven by an extension",
        "text": "RECIPE — A component driven by an extension. Inside a Base COMP make a Text DAT "
                "MyExt with language='python' holding class MyExt with __init__(self, ownerComp). On "
                "the component set ext0object, as a constant, to op('./MyExt').module.MyExt(me), and "
                "turn ext0promote on. Add custom parameters. TouchDesigner calls no method when one "
                "changes: put a Parameter Execute DAT inside with op='..', pars='*', custom on, "
                "builtin off, valuechange and onpulse on, whose callbacks call "
                "par.owner.ext.MyExt.SomeMethod(). Check: comp.extensions holds no None. If it does, "
                "the traceback is in the component's scriptErrors(); errors() is empty. Keywords: "
                "extension, python class, custom parameter callback, promoted method, ext.",
        "ops": ["Base COMP", "Text DAT", "Parameter Execute DAT"],
        "hydrate": "get_parameter_detail('Base COMP', 'ext0object')",
    },
    # The palette's Lister and TreeLister have no operator entry: what their users need is
    # here and in the notes on their concept rows (ingest_concepts).
    {   # T47 F1, F2, F3, F4, F30
        "id": "list_ui_which_component",
        "title": "List or table UI: which component, and how to get it",
        "text": "RECIPE — List or table UI: which component, and how to get it. List COMP: you write "
                "the init callbacks yourself, for a small fixed grid or full control. Lister "
                "(palette): a flat table with sort, filter, select, edit and buttons, fed from a "
                "table or Python data. TreeLister (palette): the same with branches that open and "
                "close. Load one into a component with comp.loadTox(app.paletteFolder + "
                "'/UI/lister.tox'), or '/UI/treeLister.tox'. loadTox gives a Base COMP; the parameters "
                "and methods are on the lister List COMP inside it (for a TreeLister, on the "
                "treeLister Container COMP inside). Do not rebuild one by cloning "
                "op.TDTox.op('lister') into a new List COMP: it gets the children and the parameters "
                "but no extension, and nothing reports it. Keywords: list, table view, scroll list, file browser, select row, tree "
                "view, lister, treeLister.",
        "ops": ["List COMP"],
        "hydrate": "Palette:lister",
    },
    {   # T47 F2, F4, F8, F9, F10, F11, F13, F14, F15
        "id": "lister_data",
        "title": "Feed rows to a Lister",
        "text": "RECIPE — Feed rows to a Lister (palette). The parameters are on the lister List COMP "
                "inside the loaded Base COMP. Three sources: a table in Inputtabledat; a "
                "Python expression in Rawdata, giving a list of dicts or of objects (ignored while "
                "Inputtabledat is set); or, with both empty, onGetRawData(info) in the callbacks. In "
                "colDefine a column's sourceData must match the header or key exactly (case "
                "counts; tried on a table's header), or the column is empty and nothing says so. "
                "Row 0 is the header: "
                "Data[1] is the first data row, a dict by column name with rowObject, and table "
                "values are text. Values seen in colDefine: sourceDataMode string, int or constant, "
                "justify CENTERLEFT or CENTER, width a number or auto, editable 0, 1 or 2. With "
                "Refreshoninputchange on, an edit of the table refreshes on "
                "the next frame and clears the selection. A refresh undoes rows and texts changed "
                "only in the Lister. Keywords: lister data, lister empty column, raw data, fill "
                "list.",
        "ops": ["List COMP", "Table DAT"],
        "hydrate": "Palette:lister",
    },
    {   # T47 F2, F4, F16, F17, F18
        "id": "lister_sort_filter_select",
        "title": "Sort, filter and select in a Lister",
        "text": "RECIPE — Sort, filter and select in a Lister (palette). The parameters and methods are "
                "on the lister List COMP inside the loaded Base COMP. Sortcols and Filtercols take "
                "column numbers from 0, separated by spaces. A column name does nothing and nothing "
                "says so. Sortreverse reverses; a column with sourceDataMode int sorts as "
                "numbers (float not tried), string as text (10 before 2). Filterstring keeps the "
                "rows whose filter "
                "column contains the text, ignoring case. SelectRow(row) selects at once and calls "
                "onSelectRow; Selectedrows lists the row numbers (the header is 0), "
                "SelectedRowObjects the rows, and the DAT out_selected holds them. Keywords: lister "
                "sort, lister filter, selected row, search in list, sort does nothing.",
        "ops": ["List COMP"],
        "hydrate": "Palette:lister",
    },
    {   # T47 F2, F4, F20, F21, F23, F24
        "id": "lister_callbacks_and_edits",
        "title": "Lister callbacks, and writing edits back to the table",
        "text": "RECIPE — Lister callbacks, and writing edits back to the table (palette). The "
                "parameters and methods are on the lister List COMP inside the loaded Base COMP. Each "
                "callback takes one dict, info: ownerComp and callbackName always; row and rowData "
                "in onSelectRow and onDeselectRow; also col, colName and cellText in onClick; rows "
                "in onDeleteRows. onInitCell and onSetCellText run only with Advancedcallbacks on. "
                "SetCellText(row, col, text) and DeleteRows([row]) change the Lister at once. They "
                "reach the input table only with Autosyncinputtable on. An edited cell also needs "
                "Inputtablehasheaders on, a sourceDataMode the wiki text lists for this (int, float, "
                "string, version, blank, color), and a Lister column name equal to the table's "
                "header; otherwise nothing is "
                "written and nothing says so. Keywords: lister callback, "
                "onSelectRow, onClick, info dict, editable list, edit not saved.",
        "ops": ["List COMP", "Table DAT"],
        "hydrate": "Palette:lister",
    },
    {   # T47 F2, F29, F30, F31
        "id": "tree_lister",
        "title": "Show a table as a tree with a TreeLister",
        "text": "RECIPE — Show a table as a tree with a TreeLister (palette). Give it a table with a "
                "lowercase path column (rig/lights/spot1) in Treeinputtabledat; parents need no row "
                "of their own. Without that column the old tree stays and only scriptErrors() says "
                "so. Methods (on the inner treeLister Container COMP): ExpandAll(), CollapseAll(), "
                "OpenToPath(path), "
                "FromPathGetRowNum(path, startRow), FromPathsSelectRows(paths, addSelection), "
                "ReloadInput(); after ToggleExpand(id) call Refresh() on the lister inside. In a "
                "callback info['ownerComp'] is that inner lister, so the TreeLister is its "
                ".parent(), and the clicked path is info['rowData']['rowObject']['path']. "
                "Keywords: tree view, hierarchy, folder tree, expand collapse, treeLister, outliner.",
        "ops": ["List COMP", "Container COMP", "Table DAT"],
        "hydrate": "Palette:treeLister",
    },
    {   # T47 F2, F6, F30, F32
        "id": "tree_lister_json",
        "title": "Show JSON as a tree with a TreeLister",
        "text": "RECIPE — Show JSON as a tree with a TreeLister (palette). The parameters and methods "
                "are on the treeLister Container COMP inside the loaded Base COMP. Put the JSON in a "
                "Text DAT, name that DAT in Treeinputtabledat and set Inputmode to JSON. The other "
                "modes: Callbacks_Only; a table with a path column, the default; a table with path, "
                "wirePath and parentPath columns. A row's id is a tuple with one key per level: rig, "
                "then lights, for the key lights inside rig. To toggle a branch call "
                "ToggleExpand(id), then Refresh() on the lister inside. ExpandAll() raised KeyError "
                "with JSON on 2025.33550. "
                "Keywords: json tree, nested dict, json viewer, tree view, treeLister, input mode.",
        "ops": ["List COMP", "Container COMP", "Text DAT"],
        "hydrate": "Palette:treeLister",
    },
]


# How a recipe's key parameter gives its setting, in the order read: the
# patterns file writes all three (ticket 58: only the first was read, so the
# glsl_particle_swarm settings reached the KB empty).
SETTING_KEYS = ("typical_values", "value", "typical_range")


def _setting(entry: dict):
    """A key parameter's setting, whichever way the recipe writes it ('' if none)."""
    for key in SETTING_KEYS:
        if entry.get(key) not in (None, ""):
            return entry[key]
    return ""


def _patterns_from_yaml(path=None) -> list[dict]:
    """PATTERN rows from the tracked td_network_patterns.yaml (``path`` only to
    compare another copy, as ticket 53's dry comparison does). Only ``workflows``
    entries with a ``typical_chain`` become rows: the shader text under
    ``glsl_templates`` and the other top-level sections are not KB text."""
    rows = []
    data = yaml.safe_load((path or C.expertise_path("td_network_patterns.yaml")).read_text(encoding="utf-8")) or {}
    wf = data.get("workflows", data)
    for name, body in wf.items():
        if not isinstance(body, dict) or "typical_chain" not in body:
            continue
        desc = " ".join(str(body.get("description") or "").split())
        chain = []
        for step in body.get("typical_chain", []):
            ops = ", ".join(step.get("operators", []))
            role = step.get("role", "")
            chain.append(f"{step.get('step', '?')}. {role} ({ops})")
        kp = []
        for k in body.get("key_parameters", []) or []:
            kp.append(f"{k.get('operator', '')}.{k.get('param', '')}={_setting(k)}")
        conf = body.get("confidence")
        val = body.get("validated")
        text = (f"PATTERN — {name.replace('_', ' ')}: {desc}. Pipeline: " + " -> ".join(chain)
                + (". Key params: " + "; ".join(kp[:6]) if kp else "")
                + f". (validated={val}, confidence={conf}; derived from Derivative workflow templates.)")
        rows.append(C.make_row(
            f"pattern:{C.slug(name)}", text, "pattern", C.STORE_RECIPE,
            {"name": name, "pattern_name": name, "confidence": conf, "validated": bool(val),
             "license_tier": "derived-public"}))
    return rows


def build(idn: C.Identity) -> list[dict]:
    rows: list[dict] = []
    for r in RECIPES:
        rows.append(C.make_row(
            f"recipe:{r['id']}", r["text"], "recipe", C.STORE_RECIPE,
            {"name": r["id"], "title": r["title"], "operators": r.get("ops", []),
             "hydrate": r.get("hydrate", ""), "license_tier": "public"}))
    rows.extend(_patterns_from_yaml())
    return rows


# td_glsl.yaml was pinned here but never read (dead pin polluting sources.lock); since
# ticket 118 it is two files, td_glsl.yaml and td_glsl_templates.yaml, and neither is read
INPUTS = [C.expertise_path("td_network_patterns.yaml")]
