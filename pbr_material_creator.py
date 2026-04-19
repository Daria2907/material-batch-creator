bl_info = {
    "name": "Material Batch Creator",
    "author": "Custom",
    "version": (1, 2, 0),
    "blender": (3, 0, 0),
    "location": "View3D > Sidebar > Material Batch",
    "description": "Batch-create Principled BSDF materials from texture folders and ZIP archives",
    "category": "Material",
}

import bpy
import os
import re
import zipfile
import tempfile
import shutil

# ---------------------------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------------------------

PBR_CATALOG_NAME = "Material Batch"

SUPPORTED_EXTENSIONS = {
    '.png', '.jpg', '.jpeg', '.tga', '.tiff', '.tif',
    '.exr', '.hdr', '.bmp', '.webp',
}

MAP_KEYWORDS = {
    'albedo': {
        'exact_stems': ['albedo', 'basecolor', 'base_color', 'diffuse', 'color', 'col'],
        'keywords':    ['_albedo', '_basecolor', '_base_color', '_diffuse', '_color', '_col',
                        '-albedo', '-basecolor', '-base_color', '-diffuse', '-color'],
    },
    'normal': {
        'exact_stems': ['normal', 'nrm', 'nrml', 'nor'],
        'keywords':    ['_normal', '_nrm', '_nrml', '_nor', '-normal', '-nrm'],
    },
    'roughness': {
        'exact_stems': ['roughness', 'rough', 'rgh'],
        'keywords':    ['_roughness', '_rough', '_rgh', '-roughness', '-rough'],
    },
    'metallic': {
        'exact_stems': ['metallic', 'metal', 'met', 'metalness'],
        'keywords':    ['_metallic', '_metal', '_met', '_metalness', '-metallic', '-metal'],
    },
    'opacity': {
        'exact_stems': ['opacity', 'alpha', 'transparency', 'transp', 'mask'],
        'keywords':    ['_opacity', '_alpha', '_transparency', '_transp', '_mask',
                        '-opacity', '-alpha', '-transparency'],
    },
    'emission': {
        'exact_stems': ['emission', 'emissive', 'emit', 'glow'],
        'keywords':    ['_emission', '_emissive', '_emit', '_glow',
                        '-emission', '-emissive', '-emit'],
    },
    'displacement': {
        'exact_stems': ['displacement', 'disp', 'displace', 'height'],
        'keywords':    ['_displacement', '_disp', '_displace', '_height',
                        '-displacement', '-disp', '-height'],
    },
    'bump': {
        'exact_stems': ['bump', 'bmp'],
        'keywords':    ['_bump', '_bmp', '-bump'],
    },
    'ao': {
        'exact_stems': ['ao', 'ambientocclusion', 'ambient_occlusion', 'occlusion'],
        'keywords':    ['_ao', '_ambientocclusion', '_ambient_occlusion', '_occlusion',
                        '-ao', '-occlusion'],
    },
    'specular': {
        'exact_stems': ['specular', 'spec', 'specmap'],
        'keywords':    ['_specular', '_spec', '_specmap', '-specular', '-spec'],
    },
    'gloss': {
        'exact_stems': ['gloss', 'glossiness', 'smoothness', 'smooth'],
        'keywords':    ['_gloss', '_glossiness', '_smoothness', '_smooth',
                        '-gloss', '-glossiness', '-smoothness'],
    },
}

# ---------------------------------------------------------------------------
# PROPERTY GROUPS
# ---------------------------------------------------------------------------

class PBRCreatorSourceItem(bpy.types.PropertyGroup):
    path:   bpy.props.StringProperty(name="Path")
    is_zip: bpy.props.BoolProperty(name="Is ZIP", default=False)


class PBRCreatorRenameItem(bpy.types.PropertyGroup):
    mat_name: bpy.props.StringProperty(name="Material Name")
    selected: bpy.props.BoolProperty(name="Selected", default=True)


class PBRCreatorSceneProperties(bpy.types.PropertyGroup):
    sources:      bpy.props.CollectionProperty(type=PBRCreatorSourceItem)
    source_index: bpy.props.IntProperty(default=0)

    auto_assign: bpy.props.BoolProperty(
        name="Auto-Assign to Selected",
        description="Assign created materials to currently selected mesh objects",
        default=True,
    )
    skip_existing: bpy.props.BoolProperty(
        name="Skip Existing Materials",
        description="If a material with the same name already exists, leave it untouched",
        default=True,
    )
    mark_as_asset: bpy.props.BoolProperty(
        name="Mark as Asset",
        description="Mark created materials as Blender Assets so they appear in the Asset Browser and can be dragged onto meshes",
        default=False,
    )
    pack_textures: bpy.props.BoolProperty(
        name="Pack Textures",
        description="Embed texture pixel data into the .blend file so materials work even if the original texture folders are deleted or moved",
        default=False,
    )
    last_run_report: bpy.props.StringProperty(default="")

    # Core map toggles
    use_albedo:    bpy.props.BoolProperty(name="Albedo",    default=True)
    use_normal:    bpy.props.BoolProperty(name="Normal",    default=True)
    use_roughness: bpy.props.BoolProperty(name="Roughness", default=True)
    use_metallic:  bpy.props.BoolProperty(name="Metallic",  default=True)

    # Extra map toggles
    show_extra_maps:  bpy.props.BoolProperty(name="Extra Maps", default=False)
    use_opacity:      bpy.props.BoolProperty(name="Opacity / Alpha",    default=False)
    use_emission:     bpy.props.BoolProperty(name="Emission",           default=False)
    use_displacement: bpy.props.BoolProperty(name="Displacement",       default=False)
    use_bump:         bpy.props.BoolProperty(name="Bump",               default=False)
    use_ao:           bpy.props.BoolProperty(name="AO",                 default=False)
    use_specular:     bpy.props.BoolProperty(name="Specular",           default=False)
    use_gloss:        bpy.props.BoolProperty(name="Gloss / Smoothness", default=False)

    # Rename fields
    rename_find:    bpy.props.StringProperty(name="Find",        default="")
    rename_replace: bpy.props.StringProperty(name="Replace With", default="")
    rename_prefix:  bpy.props.StringProperty(name="Prefix",      default="")
    rename_suffix:  bpy.props.StringProperty(name="Suffix",      default="")

    # Tiling fields
    tiling_x: bpy.props.FloatProperty(
        name="X", description="Tiling scale on U axis",
        default=1.0, min=0.001, max=1000.0, step=10,
        update=lambda s, c: _tiling_live_update(s, c),
    )
    tiling_y: bpy.props.FloatProperty(
        name="Y", description="Tiling scale on V axis",
        default=1.0, min=0.001, max=1000.0, step=10,
        update=lambda s, c: _tiling_live_update(s, c),
    )
    tiling_lock: bpy.props.BoolProperty(
        name="Lock X/Y", description="Keep X and Y tiling values equal",
        default=True,
    )
    tiling_object_scope: bpy.props.EnumProperty(
        name="Objects",
        description="Which objects to target",
        items=[
            ('SELECTED', "Selected", "All currently selected objects in the viewport"),
            ('ALL',      "All",      "Every object in the scene"),
        ],
        default='SELECTED',
    )
    tiling_material_scope: bpy.props.EnumProperty(
        name="Materials",
        description="Which materials to apply tiling to",
        items=[
            ('ACTIVE',   "Active",           "Only the active material slot on each target object"),
            ('SELECTED', "Selected in List", "Materials checked in the Batch Rename list"),
        ],
        default='ACTIVE',
    )


# ---------------------------------------------------------------------------
# HELPERS — texture scanning
# ---------------------------------------------------------------------------

def _extract_zip(zip_path):
    """Extract a ZIP to a temp folder and return its path."""
    tmp = tempfile.mkdtemp(prefix='pbr_bmc_')
    with zipfile.ZipFile(zip_path, 'r') as zf:
        zf.extractall(tmp)
    return tmp


def _detect_map_type(stem_lower):
    # Pass 1: exact name match
    for map_type, patterns in MAP_KEYWORDS.items():
        if stem_lower in patterns['exact_stems']:
            return map_type
    # Pass 2: suffix / keyword match
    for map_type, patterns in MAP_KEYWORDS.items():
        for kw in patterns['keywords']:
            if kw in stem_lower:
                return map_type
    return None


def scan_folder_for_textures(folder_path):
    """Return {map_type: abs_filepath} for every recognised texture in folder_path."""
    result = {k: None for k in MAP_KEYWORDS}
    try:
        files = sorted(os.listdir(folder_path))
    except OSError:
        return result
    for filename in files:
        ext = os.path.splitext(filename)[1].lower()
        if ext not in SUPPORTED_EXTENSIONS:
            continue
        stem = os.path.splitext(filename)[0].lower()
        map_type = _detect_map_type(stem)
        if map_type and result[map_type] is None:
            result[map_type] = os.path.normpath(os.path.join(folder_path, filename))
    return result


def get_material_entries(source_path, is_zip=False):
    """
    Return (list of (mat_name, folder_path), tmp_dir_or_None, error_or_None).
    If the root itself contains textures → one material.
    Otherwise each subfolder → one material.
    ZIPs are extracted to a temp dir that the caller must clean up.
    """
    tmp_dir = None

    if is_zip:
        try:
            tmp_dir = _extract_zip(source_path)
        except Exception as exc:
            if tmp_dir:
                shutil.rmtree(tmp_dir, ignore_errors=True)
            return [], None, str(exc)
        scan_root = tmp_dir
        # If the ZIP contained a single top-level folder, step into it
        entries = os.listdir(scan_root)
        if len(entries) == 1 and os.path.isdir(os.path.join(scan_root, entries[0])):
            scan_root = os.path.join(scan_root, entries[0])
    else:
        scan_root = os.path.normpath(bpy.path.abspath(source_path))
        if not os.path.isdir(scan_root):
            return [], None, f"Not a valid folder: {scan_root}"

    # Root contains textures directly → single material
    if any(scan_folder_for_textures(scan_root).values()):
        if is_zip:
            mat_name = os.path.splitext(os.path.basename(source_path))[0]
        else:
            mat_name = os.path.basename(scan_root)
        return [(mat_name, scan_root)], tmp_dir, None

    # Each subfolder is one material
    results = []
    try:
        for entry in sorted(os.listdir(scan_root)):
            sub = os.path.join(scan_root, entry)
            if os.path.isdir(sub):
                results.append((entry, sub))
    except OSError as exc:
        return [], tmp_dir, str(exc)

    return results, tmp_dir, None


# ---------------------------------------------------------------------------
# HELPERS — asset catalog
# ---------------------------------------------------------------------------

def _apply_tiling_to_material(mat, scale_x, scale_y):
    """
    Ensure a Texture Coordinate → Mapping → (all image nodes) chain exists
    and set the Mapping node's Scale X/Y to the given values.
    Returns an error string on failure, or None on success.
    """
    print(f"[MatBatch] Tiling: {mat.name}  scale=({scale_x}, {scale_y})")

    if not mat.use_nodes:
        mat.use_nodes = True

    tree = mat.node_tree
    if tree is None:
        print(f"[MatBatch]   ERROR: no node tree on {mat.name}")
        return f"{mat.name}: no node tree"

    nodes = tree.nodes
    links = tree.links

    # Find or create Mapping node
    mapping = next((n for n in nodes if n.type == 'MAPPING'), None)
    if mapping is None:
        mapping = nodes.new('ShaderNodeMapping')
        mapping.location = (-800, 300)
        mapping.label = 'Tiling'
        print(f"[MatBatch]   Created Mapping node")
    else:
        print(f"[MatBatch]   Found existing Mapping node")

    # Find or create Texture Coordinate node
    tex_coord = next((n for n in nodes if n.type == 'TEX_COORD'), None)
    if tex_coord is None:
        tex_coord = nodes.new('ShaderNodeTexCoord')
        tex_coord.location = (-1050, 300)
        print(f"[MatBatch]   Created TexCoord node")

    # Link Tex Coord UV → Mapping Vector
    if not mapping.inputs['Vector'].is_linked:
        links.new(tex_coord.outputs['UV'], mapping.inputs['Vector'])
        print(f"[MatBatch]   Linked TexCoord.UV → Mapping.Vector")

    # Link Mapping → every unconnected image node
    img_count = 0
    for node in nodes:
        if node.type == 'TEX_IMAGE':
            vec_in = node.inputs.get('Vector')
            if vec_in is not None and not vec_in.is_linked:
                links.new(mapping.outputs['Vector'], vec_in)
                img_count += 1
    print(f"[MatBatch]   Linked Mapping → {img_count} image node(s)")

    # Set scale
    try:
        mapping.inputs['Scale'].default_value[0] = scale_x
        mapping.inputs['Scale'].default_value[1] = scale_y
        mapping.inputs['Scale'].default_value[2] = 1.0
        print(f"[MatBatch]   Scale set OK")
    except Exception as e:
        print(f"[MatBatch]   ERROR setting scale: {e}")
        return f"{mat.name}: could not set scale — {e}"

    # Force Blender to register the node tree change
    tree.update_tag()
    return None


def _tiling_live_update(self, context):
    """Called whenever tiling_x or tiling_y sliders change — live preview on active material."""
    try:
        ctx = context if context is not None else bpy.context
        props = ctx.scene.pbr_creator
        sx = props.tiling_x
        sy = props.tiling_x if props.tiling_lock else props.tiling_y
        print(f"[MatBatch] Live update fired: x={sx} y={sy}")
        obj = ctx.active_object
        if obj and obj.type == 'MESH' and obj.active_material:
            _apply_tiling_to_material(obj.active_material, sx, sy)
        else:
            print(f"[MatBatch]   No active mesh/material for live preview")
    except Exception as e:
        print(f"[MatBatch] Live update ERROR: {e}")


def _generate_preview_from_texture(mat):
    """
    Write the material's albedo (or first available) image into the
    material's preview slot so it shows in the Asset Browser.
    Returns True on success.
    """
    if not mat.use_nodes or mat.node_tree is None:
        return False

    # Prefer the labeled Albedo node, fall back to any image node
    albedo_img = None
    for node in mat.node_tree.nodes:
        if node.type == 'TEX_IMAGE' and node.image and node.label == 'Albedo':
            albedo_img = node.image
            break
    if albedo_img is None:
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_IMAGE' and node.image:
                albedo_img = node.image
                break
    if albedo_img is None:
        return False

    tmp = None
    try:
        PREV = 128
        tmp = albedo_img.copy()

        # Force actual pixel data to load before doing anything with it
        tmp.update()
        tmp.scale(PREV, PREV)
        tmp.update()

        # Verify the buffer is the right size before writing
        expected = PREV * PREV * 4
        pixels = list(tmp.pixels)
        if len(pixels) != expected:
            return False

        mat.preview_ensure()
        mat.preview.image_size = [PREV, PREV]
        mat.preview.image_pixels_float[:] = pixels
        return True
    except Exception:
        return False
    finally:
        if tmp is not None:
            try:
                bpy.data.images.remove(tmp)
            except Exception:
                pass


def _find_or_create_catalog(context):
    """
    Return the UUID string for the PBR_CATALOG_NAME catalog.
    First checks existing assets for a matching catalog_simple_name.
    Falls back to creating the catalog in an open Asset Browser via temp_override,
    then reads the newly-active catalog_id from the space params.
    Returns None if no Asset Browser is open and no existing catalog found.
    """
    # Re-use an existing catalog UUID if any asset already references it
    for mat in bpy.data.materials:
        if (mat.asset_data is not None
                and mat.asset_data.catalog_simple_name == PBR_CATALOG_NAME):
            return mat.asset_data.catalog_id

    # Try to create the catalog in an open Asset Browser that shows the current file
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            if area.ui_type != 'ASSETS':
                continue
            space = area.spaces.active
            params = getattr(space, 'params', None)
            if params is None:
                continue
            # Only 'LOCAL' means "Current File" — other values are external libraries
            # whose catalogs cannot be edited from Python
            lib_ref = getattr(params, 'asset_library_ref', None)
            if lib_ref != 'LOCAL':
                continue
            for region in area.regions:
                if region.type == 'WINDOW':
                    with context.temp_override(window=window, area=area, region=region):
                        bpy.ops.asset.catalog_new(parent_path=PBR_CATALOG_NAME)
                        cat_id = getattr(params, 'catalog_id', None)
                        if cat_id and cat_id not in ('', 'NONE'):
                            return cat_id
    return None


# ---------------------------------------------------------------------------
# HELPERS — material builder
# ---------------------------------------------------------------------------

def _load_image(abs_path, pack=False):
    basename = os.path.basename(abs_path)
    existing = bpy.data.images.get(basename)
    if existing and os.path.normpath(existing.filepath) == abs_path:
        return existing
    img = bpy.data.images.load(abs_path)
    if pack:
        img.pack()  # embed pixel data so the temp path can be safely deleted
    return img


def build_material(mat_name, texture_map, pack_images=False):
    mat = bpy.data.materials.new(name=mat_name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    def load(path):
        return _load_image(path, pack=pack_images)

    y = 400

    def next_y(step=220):
        nonlocal y
        cur = y
        y -= step
        return cur

    node_out  = nodes.new('ShaderNodeOutputMaterial')
    node_out.location = (480, 0)
    node_bsdf = nodes.new('ShaderNodeBsdfPrincipled')
    node_bsdf.location = (160, 0)
    links.new(node_bsdf.outputs['BSDF'], node_out.inputs['Surface'])

    # --- Albedo (+ AO mixed in) ---
    if texture_map.get('albedo'):
        ty = next_y()
        node_alb = nodes.new('ShaderNodeTexImage')
        node_alb.location = (-520, ty)
        node_alb.label = "Albedo"
        node_alb.image = load(texture_map['albedo'])
        out_color = node_alb.outputs['Color']

        if texture_map.get('ao'):
            ao_tex = nodes.new('ShaderNodeTexImage')
            ao_tex.location = (-520, ty - 220)
            ao_tex.label = "AO"
            ao_tex.image = load(texture_map['ao'])
            ao_tex.image.colorspace_settings.name = 'Non-Color'
            mix = nodes.new('ShaderNodeMixRGB')
            mix.blend_type = 'MULTIPLY'
            mix.inputs['Fac'].default_value = 1.0
            mix.location = (-160, ty - 110)
            mix.label = "AO Mix"
            links.new(out_color, mix.inputs['Color1'])
            links.new(ao_tex.outputs['Color'], mix.inputs['Color2'])
            out_color = mix.outputs['Color']
            y -= 220

        links.new(out_color, node_bsdf.inputs['Base Color'])

    elif texture_map.get('ao'):
        # AO only, no albedo
        ty = next_y()
        ao_tex = nodes.new('ShaderNodeTexImage')
        ao_tex.location = (-520, ty)
        ao_tex.label = "AO"
        ao_tex.image = load(texture_map['ao'])
        ao_tex.image.colorspace_settings.name = 'Non-Color'
        links.new(ao_tex.outputs['Color'], node_bsdf.inputs['Base Color'])

    # --- Normal (preferred) or Bump ---
    if texture_map.get('normal'):
        ty = next_y()
        node_tex = nodes.new('ShaderNodeTexImage')
        node_tex.location = (-520, ty)
        node_tex.label = "Normal"
        node_tex.image = load(texture_map['normal'])
        node_tex.image.colorspace_settings.name = 'Non-Color'
        node_nrm = nodes.new('ShaderNodeNormalMap')
        node_nrm.location = (-160, ty)
        links.new(node_tex.outputs['Color'], node_nrm.inputs['Color'])
        links.new(node_nrm.outputs['Normal'], node_bsdf.inputs['Normal'])

    elif texture_map.get('bump'):
        ty = next_y()
        node_tex = nodes.new('ShaderNodeTexImage')
        node_tex.location = (-520, ty)
        node_tex.label = "Bump"
        node_tex.image = load(texture_map['bump'])
        node_tex.image.colorspace_settings.name = 'Non-Color'
        node_bump = nodes.new('ShaderNodeBump')
        node_bump.location = (-160, ty)
        links.new(node_tex.outputs['Color'], node_bump.inputs['Height'])
        links.new(node_bump.outputs['Normal'], node_bsdf.inputs['Normal'])

    # --- Roughness (preferred) or Gloss (inverted) ---
    if texture_map.get('roughness'):
        ty = next_y()
        node = nodes.new('ShaderNodeTexImage')
        node.location = (-520, ty)
        node.label = "Roughness"
        node.image = load(texture_map['roughness'])
        node.image.colorspace_settings.name = 'Non-Color'
        links.new(node.outputs['Color'], node_bsdf.inputs['Roughness'])

    elif texture_map.get('gloss'):
        ty = next_y()
        node_tex = nodes.new('ShaderNodeTexImage')
        node_tex.location = (-520, ty)
        node_tex.label = "Gloss"
        node_tex.image = load(texture_map['gloss'])
        node_tex.image.colorspace_settings.name = 'Non-Color'
        node_inv = nodes.new('ShaderNodeInvert')
        node_inv.location = (-160, ty)
        node_inv.label = "Invert → Roughness"
        links.new(node_tex.outputs['Color'], node_inv.inputs['Color'])
        links.new(node_inv.outputs['Color'], node_bsdf.inputs['Roughness'])

    # --- Metallic ---
    if texture_map.get('metallic'):
        ty = next_y()
        node = nodes.new('ShaderNodeTexImage')
        node.location = (-520, ty)
        node.label = "Metallic"
        node.image = load(texture_map['metallic'])
        node.image.colorspace_settings.name = 'Non-Color'
        links.new(node.outputs['Color'], node_bsdf.inputs['Metallic'])

    # --- Specular ---
    if texture_map.get('specular'):
        ty = next_y()
        node = nodes.new('ShaderNodeTexImage')
        node.location = (-520, ty)
        node.label = "Specular"
        node.image = load(texture_map['specular'])
        node.image.colorspace_settings.name = 'Non-Color'
        # Compatible with both Blender 3 and 4 socket names
        spec_socket = (node_bsdf.inputs.get('Specular IOR Level')
                       or node_bsdf.inputs.get('Specular'))
        if spec_socket:
            links.new(node.outputs['Color'], spec_socket)

    # --- Emission ---
    if texture_map.get('emission'):
        ty = next_y()
        node = nodes.new('ShaderNodeTexImage')
        node.location = (-520, ty)
        node.label = "Emission"
        node.image = load(texture_map['emission'])
        emit_socket = (node_bsdf.inputs.get('Emission Color')
                       or node_bsdf.inputs.get('Emission'))
        if emit_socket:
            links.new(node.outputs['Color'], emit_socket)
        strength_socket = node_bsdf.inputs.get('Emission Strength')
        if strength_socket:
            strength_socket.default_value = 1.0

    # --- Opacity / Alpha ---
    if texture_map.get('opacity'):
        ty = next_y()
        node = nodes.new('ShaderNodeTexImage')
        node.location = (-520, ty)
        node.label = "Opacity"
        node.image = load(texture_map['opacity'])
        node.image.colorspace_settings.name = 'Non-Color'
        links.new(node.outputs['Color'], node_bsdf.inputs['Alpha'])
        mat.blend_method = 'BLEND'

    # --- Displacement ---
    if texture_map.get('displacement'):
        ty = next_y()
        node_tex = nodes.new('ShaderNodeTexImage')
        node_tex.location = (-520, ty)
        node_tex.label = "Displacement"
        node_tex.image = load(texture_map['displacement'])
        node_tex.image.colorspace_settings.name = 'Non-Color'
        node_disp = nodes.new('ShaderNodeDisplacement')
        node_disp.location = (-160, ty)
        links.new(node_tex.outputs['Color'], node_disp.inputs['Height'])
        links.new(node_disp.outputs['Displacement'], node_out.inputs['Displacement'])

    # Tag the material so the rename panel can find it
    mat['pbr_creator_addon'] = True
    # Store the original source folder name so skip_existing still works after Clean Names
    mat['pbr_source_name'] = mat_name
    return mat


def assign_material_to_objects(material, objects):
    for obj in objects:
        if obj.type != 'MESH':
            continue
        if len(obj.material_slots) == 0:
            obj.data.materials.append(material)
        else:
            obj.material_slots[0].material = material


def get_addon_materials():
    return [m for m in bpy.data.materials if m.get('pbr_creator_addon')]


def clean_material_name(name):
    """Strip format suffixes, resolution tags, and trailing number/variant codes."""
    name = re.sub(r'[-_](png|jpg|jpeg|tga|tiff?|exr|hdr|bmp|webp)$', '', name, flags=re.IGNORECASE)
    name = re.sub(r'[-_]\d+[kK]$', '', name)
    name = re.sub(r'\d+[A-Za-z]?$', '', name)
    name = name.rstrip('-_')
    return name


# ---------------------------------------------------------------------------
# OPERATORS — source list
# ---------------------------------------------------------------------------

class PBRCREATOR_OT_add_folder(bpy.types.Operator):
    bl_idname      = "pbr_creator.add_folder"
    bl_label       = "Add Folder"
    bl_description = "Browse and add a texture root folder to the batch list"

    directory: bpy.props.StringProperty(subtype='DIR_PATH')

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        item = context.scene.pbr_creator.sources.add()
        item.path = self.directory.rstrip('/\\')
        return {'FINISHED'}


class PBRCREATOR_OT_add_zip(bpy.types.Operator):
    bl_idname      = "pbr_creator.add_zip"
    bl_label       = "Add ZIP"
    bl_description = "Add a ZIP archive containing texture folders to the batch list"

    filepath:    bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default="*.zip", options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if not self.filepath.lower().endswith('.zip'):
            self.report({'WARNING'}, "Selected file is not a ZIP.")
            return {'CANCELLED'}
        item = context.scene.pbr_creator.sources.add()
        item.path   = self.filepath
        item.is_zip = True
        return {'FINISHED'}


class PBRCREATOR_OT_remove_source(bpy.types.Operator):
    bl_idname      = "pbr_creator.remove_source"
    bl_label       = "Remove"
    bl_description = "Remove selected entry from the batch list"

    def execute(self, context):
        props = context.scene.pbr_creator
        idx = props.source_index
        if 0 <= idx < len(props.sources):
            props.sources.remove(idx)
            props.source_index = max(0, idx - 1)
        return {'FINISHED'}


class PBRCREATOR_OT_clear_sources(bpy.types.Operator):
    bl_idname      = "pbr_creator.clear_sources"
    bl_label       = "Clear All"
    bl_description = "Remove every entry from the batch list"

    def execute(self, context):
        context.scene.pbr_creator.sources.clear()
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# OPERATORS — batch create
# ---------------------------------------------------------------------------

class PBRCREATOR_OT_batch_create(bpy.types.Operator):
    bl_idname      = "pbr_creator.batch_create"
    bl_label       = "Batch Create Materials"
    bl_description = "Create materials from all listed folders"
    bl_options     = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props   = context.scene.pbr_creator
        sources = props.sources

        if not sources:
            self.report({'WARNING'}, "No folders in the list. Add a folder first.")
            return {'CANCELLED'}

        enabled_maps = {
            k for k, flag in (
                ('albedo',       props.use_albedo),
                ('normal',       props.use_normal),
                ('roughness',    props.use_roughness),
                ('metallic',     props.use_metallic),
                ('opacity',      props.use_opacity),
                ('emission',     props.use_emission),
                ('displacement', props.use_displacement),
                ('bump',         props.use_bump),
                ('ao',           props.use_ao),
                ('specular',     props.use_specular),
                ('gloss',        props.use_gloss),
            ) if flag
        }

        selected_objects = list(context.selected_objects) if props.auto_assign else []
        catalog_id   = _find_or_create_catalog(context) if props.mark_as_asset else None
        created      = []
        skipped      = []
        no_textures  = []
        missing_report = {}
        tmp_dirs     = []

        for src in sources:
            entries, tmp_dir, err = get_material_entries(src.path, src.is_zip)
            if tmp_dir:
                tmp_dirs.append(tmp_dir)
            if err:
                self.report({'WARNING'}, f"Could not read '{os.path.basename(src.path)}': {err}")
                continue
            if not entries:
                self.report({'WARNING'}, f"No subfolders found in '{os.path.basename(src.path)}'.")
                continue

            for mat_name, folder_path in entries:
                if props.skip_existing:
                    # Check by current name OR by original source name stored on the material
                    already_exists = (
                        bpy.data.materials.get(mat_name) or
                        next((m for m in bpy.data.materials if m.get('pbr_source_name') == mat_name), None)
                    )
                    if already_exists:
                        skipped.append(mat_name)
                        continue

                full_map    = scan_folder_for_textures(folder_path)
                texture_map = {k: (v if k in enabled_maps else None) for k, v in full_map.items()}

                if not any(texture_map.values()):
                    no_textures.append(mat_name)
                    continue

                missing = [k for k in enabled_maps if not texture_map.get(k)]
                if missing:
                    missing_report[mat_name] = missing

                mat = build_material(mat_name, texture_map, pack_images=props.pack_textures)
                if props.mark_as_asset:
                    mat.asset_mark()
                    if catalog_id:
                        mat.asset_data.catalog_id = catalog_id
                if props.auto_assign and selected_objects:
                    assign_material_to_objects(mat, selected_objects)
                created.append(mat_name)

        for d in tmp_dirs:
            shutil.rmtree(d, ignore_errors=True)

        report = (f"Created {len(created)}  |  "
                  f"Skipped {len(skipped)}  |  "
                  f"No textures {len(no_textures)}")
        props.last_run_report = report
        self.report({'INFO'}, report)

        # Auto-refresh the rename list so new materials appear immediately
        items = context.scene.pbr_rename_items
        items.clear()
        for mat in get_addon_materials():
            item = items.add()
            item.mat_name = mat.name
            item.selected = True

        if missing_report:
            lines = list(missing_report.items())

            def draw_popup(self_popup, context):
                layout = self_popup.layout
                layout.label(text="Some maps were not found:")
                layout.separator()
                for name, missing in lines:
                    layout.label(text=f"{name}:  missing {', '.join(missing)}", icon='ERROR')

            context.window_manager.popup_menu(draw_popup, title="Missing Texture Maps", icon='INFO')

        return {'FINISHED'}


# ---------------------------------------------------------------------------
# OPERATORS — rename panel
# ---------------------------------------------------------------------------

class PBRCREATOR_OT_refresh_rename_list(bpy.types.Operator):
    bl_idname      = "pbr_creator.refresh_rename_list"
    bl_label       = "Refresh"
    bl_description = "Rebuild the list from all addon-created materials"
    bl_options     = {'REGISTER', 'UNDO'}

    def execute(self, context):
        items = context.scene.pbr_rename_items
        items.clear()
        for mat in get_addon_materials():
            item = items.add()
            item.mat_name = mat.name
            item.selected = True
        return {'FINISHED'}


class PBRCREATOR_OT_select_all_rename(bpy.types.Operator):
    bl_idname  = "pbr_creator.select_all_rename"
    bl_label   = "All"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for item in context.scene.pbr_rename_items:
            item.selected = True
        return {'FINISHED'}


class PBRCREATOR_OT_deselect_all_rename(bpy.types.Operator):
    bl_idname  = "pbr_creator.deselect_all_rename"
    bl_label   = "None"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for item in context.scene.pbr_rename_items:
            item.selected = False
        return {'FINISHED'}


class PBRCREATOR_OT_batch_rename(bpy.types.Operator):
    bl_idname      = "pbr_creator.batch_rename"
    bl_label       = "Apply Rename"
    bl_description = "Apply find/replace, prefix, and suffix to selected materials"
    bl_options     = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.pbr_creator
        items = context.scene.pbr_rename_items
        count = 0
        for item in items:
            if not item.selected:
                continue
            mat = bpy.data.materials.get(item.mat_name)
            if mat is None:
                continue
            new_name = mat.name
            if props.rename_find:
                new_name = new_name.replace(props.rename_find, props.rename_replace)
            if props.rename_prefix:
                new_name = props.rename_prefix + new_name
            if props.rename_suffix:
                new_name = new_name + props.rename_suffix
            if new_name != mat.name:
                mat.name = new_name
                item.mat_name = mat.name
                count += 1
        self.report({'INFO'}, f"Renamed {count} material(s).")
        return {'FINISHED'}


class PBRCREATOR_OT_clean_names(bpy.types.Operator):
    bl_idname      = "pbr_creator.clean_names"
    bl_label       = "Clean Names"
    bl_description = ("Strip format suffixes (PNG, JPG), resolution tags (1K, 2K), "
                      "and trailing number/variant codes from selected material names")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        items = context.scene.pbr_rename_items
        count = 0
        for item in items:
            if not item.selected:
                continue
            mat = bpy.data.materials.get(item.mat_name)
            if mat is None:
                continue
            new_name = clean_material_name(mat.name)
            if new_name and new_name != mat.name:
                mat.name = new_name
                item.mat_name = mat.name
                count += 1
        self.report({'INFO'}, f"Cleaned {count} material name(s).")
        return {'FINISHED'}


class PBRCREATOR_OT_remove_materials(bpy.types.Operator):
    bl_idname      = "pbr_creator.remove_materials"
    bl_label       = "Remove Selected Materials"
    bl_description = "Permanently delete selected materials from this file"
    bl_options     = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        if not any(i.selected for i in context.scene.pbr_rename_items):
            self.report({'WARNING'}, "No materials selected.")
            return {'CANCELLED'}
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        items     = context.scene.pbr_rename_items
        to_remove = [i.mat_name for i in items if i.selected]
        count = 0
        for name in to_remove:
            mat = bpy.data.materials.get(name)
            if mat:
                bpy.data.materials.remove(mat)
                count += 1
        items.clear()
        for mat in get_addon_materials():
            item = items.add()
            item.mat_name = mat.name
            item.selected = False
        self.report({'INFO'}, f"Removed {count} material(s).")
        return {'FINISHED'}


class PBRCREATOR_OT_apply_tiling(bpy.types.Operator):
    bl_idname      = "pbr_creator.apply_tiling"
    bl_label       = "Apply Tiling"
    bl_description = "Apply the tiling values to the target materials"
    bl_options     = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.pbr_creator
        sx = props.tiling_x
        sy = props.tiling_x if props.tiling_lock else props.tiling_y

        target_mats = []

        if props.tiling_material_scope == 'SELECTED':
            # Use checked materials from the Batch Rename list
            for item in context.scene.pbr_rename_items:
                if item.selected:
                    mat = bpy.data.materials.get(item.mat_name)
                    if mat and mat not in target_mats:
                        target_mats.append(mat)
        else:
            # Active slot on target objects
            if props.tiling_object_scope == 'SELECTED':
                objects = [o for o in context.selected_objects if o.type == 'MESH']
            else:  # ALL
                objects = [o for o in bpy.data.objects if o.type == 'MESH']

            for obj in objects:
                mat = obj.active_material
                if mat and mat not in target_mats:
                    target_mats.append(mat)

        if not target_mats:
            self.report({'WARNING'}, "No materials found. Check your Objects/Materials settings.")
            return {'CANCELLED'}

        errors = []
        count = 0
        for mat in target_mats:
            err = _apply_tiling_to_material(mat, sx, sy)
            if err:
                errors.append(err)
            else:
                count += 1

        if errors:
            self.report({'WARNING'}, f"Applied to {count}, errors: {'; '.join(errors[:3])}")
        else:
            self.report({'INFO'}, f"Tiling applied to {count} material(s).")
        return {'FINISHED'}


class PBRCREATOR_OT_reset_tiling(bpy.types.Operator):
    bl_idname      = "pbr_creator.reset_tiling"
    bl_label       = "Reset Tiling"
    bl_description = "Reset tiling sliders to 1.0 and update target materials"
    bl_options     = {'REGISTER', 'UNDO'}

    def execute(self, context):
        props = context.scene.pbr_creator
        props.tiling_x = 1.0
        props.tiling_y = 1.0
        return {'FINISHED'}


class PBRCREATOR_OT_mark_as_asset(bpy.types.Operator):
    bl_idname      = "pbr_creator.mark_as_asset"
    bl_label       = "Mark Selected as Assets"
    bl_description = "Mark checked materials as Blender assets and add them to the Material Batch catalog"
    bl_options     = {'REGISTER', 'UNDO'}

    def execute(self, context):
        items = context.scene.pbr_rename_items
        selected = [i.mat_name for i in items if i.selected]
        if not selected:
            self.report({'WARNING'}, "No materials checked.")
            return {'CANCELLED'}

        catalog_id = _find_or_create_catalog(context)
        count = 0
        for name in selected:
            mat = bpy.data.materials.get(name)
            if mat is None:
                continue
            if mat.asset_data is None:
                mat.asset_mark()
            if catalog_id:
                mat.asset_data.catalog_id = catalog_id
            count += 1

        self.report({'INFO'}, f"Marked {count} material(s) as assets.")
        return {'FINISHED'}


class PBRCREATOR_OT_generate_previews(bpy.types.Operator):
    bl_idname      = "pbr_creator.generate_previews"
    bl_label       = "Generate Previews"
    bl_description = "Render Asset Browser preview thumbnails for checked materials"
    bl_options     = {'REGISTER'}

    def execute(self, context):
        items = context.scene.pbr_rename_items
        selected = [i.mat_name for i in items if i.selected]
        if not selected:
            self.report({'WARNING'}, "No materials checked.")
            return {'CANCELLED'}

        count = 0
        failed = 0
        for name in selected:
            mat = bpy.data.materials.get(name)
            if mat is None:
                continue
            if mat.asset_data is None:
                mat.asset_mark()
            if _generate_preview_from_texture(mat):
                count += 1
            else:
                failed += 1

        msg = f"Generated previews for {count} material(s)."
        if failed:
            msg += f" {failed} had no readable texture."
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class PBRCREATOR_OT_unmark_as_asset(bpy.types.Operator):
    bl_idname      = "pbr_creator.unmark_as_asset"
    bl_label       = "Unmark Selected Assets"
    bl_description = "Remove the asset flag from checked materials"
    bl_options     = {'REGISTER', 'UNDO'}

    def execute(self, context):
        items = context.scene.pbr_rename_items
        selected = [i.mat_name for i in items if i.selected]
        if not selected:
            self.report({'WARNING'}, "No materials checked.")
            return {'CANCELLED'}

        count = 0
        for name in selected:
            mat = bpy.data.materials.get(name)
            if mat and mat.asset_data is not None:
                mat.asset_clear()
                count += 1

        self.report({'INFO'}, f"Unmarked {count} material(s).")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# UI LISTS
# ---------------------------------------------------------------------------

class PBRCREATOR_UL_source_list(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname):
        label   = os.path.basename(item.path) or item.path
        icon_id = 'PACKAGE' if item.is_zip else 'FILE_FOLDER'
        layout.label(text=label, icon=icon_id)


class PBRCREATOR_UL_rename_list(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname):
        row = layout.row(align=True)
        row.prop(item, "selected", text="")
        row.label(text=item.mat_name, icon='MATERIAL')


# ---------------------------------------------------------------------------
# PANELS
# ---------------------------------------------------------------------------

class PBRCREATOR_PT_main(bpy.types.Panel):
    bl_label       = "Material Batch Creator"
    bl_idname      = "PBRCREATOR_PT_main"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "Material Batch"

    def draw(self, context):
        layout = self.layout
        props  = context.scene.pbr_creator

        # --- Source list ---
        box = layout.box()
        box.label(text="Texture Folders", icon='FILE_FOLDER')
        row = box.row()
        row.template_list(
            "PBRCREATOR_UL_source_list", "",
            props, "sources",
            props, "source_index",
            rows=4,
        )
        col = row.column(align=True)
        col.operator("pbr_creator.add_folder",    icon='ADD',     text="")
        col.operator("pbr_creator.add_zip",       icon='PACKAGE', text="")
        col.separator()
        col.operator("pbr_creator.remove_source", icon='REMOVE',  text="")
        col.separator()
        col.operator("pbr_creator.clear_sources", icon='TRASH',   text="")

        # --- Core map toggles ---
        layout.separator()
        layout.label(text="Texture Maps to Use:")
        grid = layout.grid_flow(row_major=True, columns=2, align=True)
        grid.prop(props, "use_albedo")
        grid.prop(props, "use_normal")
        grid.prop(props, "use_roughness")
        grid.prop(props, "use_metallic")

        # --- Extra maps (collapsible) ---
        box2 = layout.box()
        box2.prop(
            props, "show_extra_maps",
            icon='TRIA_DOWN' if props.show_extra_maps else 'TRIA_RIGHT',
            emboss=False,
            text="Extra Maps",
        )
        if props.show_extra_maps:
            grid2 = box2.grid_flow(row_major=True, columns=2, align=True)
            grid2.prop(props, "use_ao")
            grid2.prop(props, "use_emission")
            grid2.prop(props, "use_opacity")
            grid2.prop(props, "use_specular")
            grid2.prop(props, "use_displacement")
            grid2.prop(props, "use_bump")
            grid2.prop(props, "use_gloss")

        # --- Options ---
        layout.separator()
        col = layout.column(align=True)
        col.prop(props, "skip_existing")
        col.prop(props, "auto_assign")
        col.prop(props, "mark_as_asset")
        col.prop(props, "pack_textures")

        # --- Run ---
        layout.separator()
        layout.operator("pbr_creator.batch_create", icon='MATERIAL', text="Batch Create Materials")

        if props.last_run_report:
            layout.separator()
            layout.box().label(text=props.last_run_report, icon='INFO')


class PBRCREATOR_PT_rename(bpy.types.Panel):
    bl_label       = "Batch Rename"
    bl_idname      = "PBRCREATOR_PT_rename"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "Material Batch"
    bl_options     = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        props  = context.scene.pbr_creator
        scene  = context.scene

        row = layout.row(align=True)
        row.operator("pbr_creator.refresh_rename_list", icon='FILE_REFRESH', text="Refresh List")
        row.operator("pbr_creator.select_all_rename",   text="All")
        row.operator("pbr_creator.deselect_all_rename", text="None")

        layout.template_list(
            "PBRCREATOR_UL_rename_list", "",
            scene, "pbr_rename_items",
            scene, "pbr_rename_active_index",
            rows=4,
        )

        layout.separator()

        box = layout.box()
        box.label(text="Find / Replace")
        box.prop(props, "rename_find")
        box.prop(props, "rename_replace")

        box2 = layout.box()
        box2.label(text="Add Affixes")
        box2.prop(props, "rename_prefix")
        box2.prop(props, "rename_suffix")

        layout.separator()
        row = layout.row(align=True)
        row.operator("pbr_creator.batch_rename", icon='OUTLINER_DATA_FONT', text="Apply Rename")
        row.operator("pbr_creator.clean_names",  icon='BRUSH_DATA',         text="Clean Names")

        layout.separator()
        row = layout.row(align=True)
        row.operator("pbr_creator.mark_as_asset",      icon='ASSET_MANAGER', text="Mark as Assets")
        row.operator("pbr_creator.unmark_as_asset",    icon='X',             text="Unmark")
        layout.operator("pbr_creator.generate_previews", icon='RESTRICT_RENDER_OFF', text="Generate Previews")

        layout.separator()
        row = layout.row()
        row.alert = True
        row.operator("pbr_creator.remove_materials", icon='TRASH', text="Remove Selected Materials")


class PBRCREATOR_PT_tiling(bpy.types.Panel):
    bl_label       = "Tiling"
    bl_idname      = "PBRCREATOR_PT_tiling"
    bl_space_type  = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category    = "Material Batch"
    bl_options     = {'DEFAULT_CLOSED'}

    def draw(self, context):
        layout = self.layout
        props  = context.scene.pbr_creator

        # --- Scope ---
        box = layout.box()
        box.label(text="Target", icon='RESTRICT_SELECT_OFF')

        col = box.column(align=True)
        col.label(text="Objects:")
        col.prop(props, "tiling_object_scope", expand=True)

        col2 = box.column(align=True)
        col2.label(text="Materials:")
        col2.prop(props, "tiling_material_scope", expand=True)

        # When using Selected in List, objects setting is irrelevant
        if props.tiling_material_scope == 'SELECTED':
            box.label(text="Using Batch Rename list selection", icon='INFO')

        layout.separator()

        # --- Sliders ---
        col = layout.column(align=True)
        if props.tiling_lock:
            row = col.row(align=True)
            row.prop(props, "tiling_x", text="Scale")
            row.prop(props, "tiling_lock", text="", icon='LOCKED')
        else:
            row = col.row(align=True)
            row.prop(props, "tiling_x", text="X")
            row.prop(props, "tiling_lock", text="", icon='UNLOCKED')
            col.prop(props, "tiling_y", text="Y")

        layout.separator()

        # --- Live preview indicator ---
        obj = context.active_object
        active_mat = obj.active_material if (obj and obj.type == 'MESH') else None
        if active_mat:
            layout.label(text=f"Live: {active_mat.name}", icon='MATERIAL')
        else:
            layout.label(text="No active material for live preview", icon='ERROR')

        layout.separator()

        # --- Buttons ---
        row = layout.row(align=True)
        row.operator("pbr_creator.apply_tiling", icon='CHECKMARK', text="Apply Tiling")
        row.operator("pbr_creator.reset_tiling", icon='LOOP_BACK', text="")


# ---------------------------------------------------------------------------
# REGISTRATION
# ---------------------------------------------------------------------------

classes = (
    PBRCreatorSourceItem,
    PBRCreatorRenameItem,
    PBRCreatorSceneProperties,
    PBRCREATOR_UL_source_list,
    PBRCREATOR_UL_rename_list,
    PBRCREATOR_OT_add_folder,
    PBRCREATOR_OT_add_zip,
    PBRCREATOR_OT_remove_source,
    PBRCREATOR_OT_clear_sources,
    PBRCREATOR_OT_batch_create,
    PBRCREATOR_OT_refresh_rename_list,
    PBRCREATOR_OT_select_all_rename,
    PBRCREATOR_OT_deselect_all_rename,
    PBRCREATOR_OT_batch_rename,
    PBRCREATOR_OT_clean_names,
    PBRCREATOR_OT_remove_materials,
    PBRCREATOR_OT_apply_tiling,
    PBRCREATOR_OT_reset_tiling,
    PBRCREATOR_OT_mark_as_asset,
    PBRCREATOR_OT_generate_previews,
    PBRCREATOR_OT_unmark_as_asset,
    PBRCREATOR_PT_main,
    PBRCREATOR_PT_rename,
    PBRCREATOR_PT_tiling,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.pbr_creator             = bpy.props.PointerProperty(type=PBRCreatorSceneProperties)
    bpy.types.Scene.pbr_rename_items        = bpy.props.CollectionProperty(type=PBRCreatorRenameItem)
    bpy.types.Scene.pbr_rename_active_index = bpy.props.IntProperty(default=0)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
    del bpy.types.Scene.pbr_creator
    del bpy.types.Scene.pbr_rename_items
    del bpy.types.Scene.pbr_rename_active_index


if __name__ == "__main__":
    register()
