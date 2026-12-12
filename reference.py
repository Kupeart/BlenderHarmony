"""Reference layers: an image or a video to draw over, or a sound to time to, with a row in the timeline like any layer.

- (12-11) Sound: the sound of an audio file or of a video. A sound strip in the scene's sequencer plays it (in sync,
  scrubbing on); its row shows the waveform, the eye mutes it, the opacity strip is its volume; Export WAV.
  gp["bh_refs"] keeps "SOUND:<strip name>" for it

- the picture is a Blender image empty (it never renders: reference only), fixed in the scene, facing the camera
- its row is an empty Grease Pencil layer "Ref · name": the eye hides it, the opacity strip fades it,
  dragging the row to the top puts it in front of the drawings, anywhere else it is behind them
- it can't be picked (Alt + right click, clicks in the view) and can't be drawn on (the layer stays locked)
- gp["bh_refs"] = json {layer name: empty name}
"""
import json
import os
import bpy
from . import core

PREFIX = "Ref · "
SOUND_TAG = "SOUND:"
AUDIO_EXT = {".wav", ".mp3", ".ogg", ".flac", ".m4a", ".aac", ".opus", ".wma", ".aif", ".aiff"}
MOVIE_EXT = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg", ".ogv", ".gif"}


# ---------------------------------------------------------------- the map
def refs(ob):
    """{layer name: empty name} of this character"""
    if ob is None or ob.type != 'GREASEPENCIL':
        return {}
    try:
        return dict(json.loads(ob.data.get("bh_refs", "") or "{}"))
    except (ValueError, TypeError):
        return {}


def _save(ob, m):
    ob.data["bh_refs"] = json.dumps(m)


def ref_layer_names(ob):
    if ob is None or ob.type != 'GREASEPENCIL' or "bh_refs" not in ob.data:
        return set()
    return set(refs(ob))


def is_sound(ob, layer_name):
    return str(refs(ob).get(layer_name, "")).startswith(SOUND_TAG)


def strip_of(scene, ob, layer_name):
    """the sound strip of a Sound reference row (or None)"""
    v = str(refs(ob).get(layer_name, ""))
    if not v.startswith(SOUND_TAG) or scene is None or scene.sequence_editor is None:
        return None
    sed = scene.sequence_editor
    st = sed.strips_all.get(v[len(SOUND_TAG):])
    if st is None:                                   # renamed: find it by its mark
        st = next((x for x in sed.strips_all if x.get("bh_ref_layer") == layer_name
                   and x.get("bh_ref_char") == ob.name), None)
        if st is not None:
            m = refs(ob)
            m[layer_name] = SOUND_TAG + st.name
            _save(ob, m)
    return st


def empty_of(ob, layer_name):
    en = refs(ob).get(layer_name)
    if str(en or "").startswith(SOUND_TAG):
        return None
    E = bpy.data.objects.get(en) if en else None
    if E is None:           # renamed in the outliner: find it by its mark
        E = next((o for o in bpy.data.objects if o.get("bh_ref_layer") == layer_name
                  and o.get("bh_ref_char") == ob.name), None)
        if E is not None:
            m = refs(ob)
            m[layer_name] = E.name
            _save(ob, m)
    return E


def renamed(ob, old, new):
    """the layer was renamed (masks.rename_layer): follow it"""
    m = refs(ob)
    if old not in m or old == new:
        return
    m[new] = m.pop(old)
    _save(ob, m)
    if str(m[new]).startswith(SOUND_TAG):
        sc = bpy.context.scene
        sed = sc.sequence_editor if sc else None
        st = sed.strips_all.get(m[new][len(SOUND_TAG):]) if sed else None
        if st is not None:
            st["bh_ref_layer"] = new
        return
    E = bpy.data.objects.get(m[new])
    if E is not None:
        E["bh_ref_layer"] = new


# ---------------------------------------------------------------- placing
def _is_movie(path):
    return os.path.splitext(path)[1].lower() in MOVIE_EXT


def fit(scene, ob, E):
    """centre the picture in the camera frame (on the character's plane), as big as fits, facing the camera"""
    from . import view2d
    img = E.data
    w, h = (img.size[0], img.size[1]) if img is not None and img.size[0] > 0 and img.size[1] > 0 else (16, 9)
    corners = view2d.frame_corners(scene, ob)
    E.empty_image_offset = (-0.5, -0.5)
    if corners is None:
        from mathutils import Euler
        from . import room3d
        E.location = room3d._world_centre(ob) if ob is not None else (0, 0, 0)
        E.rotation_euler = Euler((1.5707963, 0, 0))
        E.empty_display_size = 4.0
        return
    c = sum(corners, corners[0] * 0) / 4
    fw = (corners[0] - corners[3]).length
    fh = (corners[0] - corners[1]).length
    s = min(fw / w, fh / h)
    E.location = c
    E.rotation_euler = scene.camera.matrix_world.to_euler()
    E.empty_display_size = max(w, h) * s


def add(context, ob, path, name=""):
    """-> the new layer name"""
    path = bpy.path.abspath(path)
    img = bpy.data.images.load(path, check_existing=True)
    if _is_movie(path) and img.source != 'MOVIE':
        img.source = 'MOVIE'
    stem = name.strip() or os.path.splitext(os.path.basename(path))[0]
    gp = ob.data
    act = gp.layers.active
    L = gp.layers.new(PREFIX + stem)
    if act is not None:                          # (12-11) the part you work on stays picked
        gp.layers.active = act
    try:                                         # on top: in front of the drawings
        gp.layers.move_top(L)
    except (AttributeError, RuntimeError):
        pass
    L.lock = True
    L.opacity = 0.5                              # see through it to draw over it
    E = bpy.data.objects.new(L.name, None)
    E.empty_display_type = 'IMAGE'
    E.data = img
    E["bh_ref_layer"] = L.name
    E["bh_ref_char"] = ob.name
    E["bh_ref_offset"] = 0
    E.use_empty_image_alpha = True
    E.show_empty_image_perspective = True
    E.show_empty_image_orthographic = True
    E.show_empty_image_only_axis_aligned = False
    E.hide_select = True
    E.hide_render = True
    col = ob.users_collection[0] if ob.users_collection else context.scene.collection
    col.objects.link(E)
    fit(context.scene, ob, E)
    m = refs(ob)
    m[L.name] = E.name
    _save(ob, m)
    _set_video(context.scene, E)
    sync(context.scene)
    return L.name


def _set_video(scene, E):
    img = E.data
    if img is None or img.source != 'MOVIE':
        return
    iu = E.image_user
    iu.frame_duration = max(1, img.frame_duration)
    iu.frame_start = scene.frame_start + int(E.get("bh_ref_offset", 0))
    iu.frame_offset = 0
    iu.use_auto_refresh = True
    iu.use_cyclic = False


def add_sound(context, ob, path, name=""):
    """a Sound reference from an audio file or a video's soundtrack -> the new layer name"""
    sc = context.scene
    path = bpy.path.abspath(path)
    stem = name.strip() or os.path.splitext(os.path.basename(path))[0]
    sed = sc.sequence_editor or sc.sequence_editor_create()
    ch = 1 + max((x.channel for x in sed.strips_all), default=0)
    st = sed.strips.new_sound(name=PREFIX + stem, filepath=path, channel=min(ch, 128), frame_start=sc.frame_start)
    if st.sound is None or aud_length(st) <= 0:
        sed.strips.remove(st)
        raise RuntimeError("no sound in that file")
    gp = ob.data
    act = gp.layers.active
    L = gp.layers.new(PREFIX + stem + " (sound)")
    if act is not None:
        gp.layers.active = act
    L.lock = True
    L.opacity = 1.0                               # (the opacity strip = the volume)
    st["bh_ref_layer"] = L.name
    st["bh_ref_char"] = ob.name
    m = refs(ob)
    m[L.name] = SOUND_TAG + st.name
    _save(ob, m)
    sc.sync_mode = 'AUDIO_SYNC'                   # play in step with the sound (frames drop, the sound never drifts)
    sc.use_audio_scrub = True                     # hear it while scrubbing the timeline (lip sync)
    if sc.frame_end < st.frame_final_end - 1:
        sc.frame_end = st.frame_final_end - 1
    sync(sc)
    return L.name


def aud_length(st):
    """seconds of sound in the strip's file (0 when it can't be read)"""
    try:
        import aud
        s_ = aud.Sound(bpy.path.abspath(st.sound.filepath))
        r, _c = s_.specs
        return s_.length / r if r else 0.0
    except Exception:                             # noqa: BLE001 (no audio stream, unreadable file)
        return 0.0


_waves = {}


def waveform(scene, st):
    """(first frame, peaks per frame 0..1) of a sound strip, cached"""
    if st is None or st.sound is None:
        return None
    fps = scene.render.fps / scene.render.fps_base
    path = bpy.path.abspath(st.sound.filepath)
    key = (path, round(fps, 3))
    if key not in _waves:
        try:
            import aud
            import numpy as np
            R = 2400
            d = aud.Sound(path).rechannel(1).resample(R, False).data()[:, 0]
            spf = R / fps
            n = int(len(d) / spf) + 1
            idx = (np.arange(len(d)) / spf).astype(np.int64)
            peaks = np.zeros(n, np.float32)
            np.maximum.at(peaks, idx, np.abs(d))
            top = float(np.percentile(peaks, 99)) if len(peaks) else 1.0
            _waves[key] = np.clip(peaks / max(top, 1e-6), 0, 1)
        except Exception:                         # noqa: BLE001
            _waves[key] = None
    w = _waves[key]
    return None if w is None else (st.frame_start, w)


def export_wav(st, filepath):
    import aud
    src = aud.Sound(bpy.path.abspath(st.sound.filepath))
    r, c = src.specs
    src.write(filepath, int(r), int(c), aud.FORMAT_S16, aud.CONTAINER_WAV, aud.CODEC_PCM)


def remove(ob, layer_name):
    m = refs(ob)
    sc = bpy.context.scene
    st = strip_of(sc, ob, layer_name)
    if st is not None:
        sc.sequence_editor.strips.remove(st)
    E = empty_of(ob, layer_name)
    m.pop(layer_name, None)
    _save(ob, m)
    if E is not None:
        img = E.data
        bpy.data.objects.remove(E)
        if img is not None and img.users == 0:
            bpy.data.images.remove(img)
    L = ob.data.layers.get(layer_name)
    if L is not None:
        L.lock = False
        ob.data.layers.remove(L)


# ---------------------------------------------------------------- keeping the picture in step with its row
def _front(ob, L):
    """nothing but references above it -> drawn in front of the drawings"""
    rn = ref_layer_names(ob)
    layers = list(ob.data.layers)
    try:
        i = next(k for k, X in enumerate(layers) if X.name == L.name)
    except StopIteration:
        return True
    return all(X.name in rn for X in layers[i + 1:])


def sync(scene):
    for ob in scene.objects:
        if ob.type != 'GREASEPENCIL' or "bh_refs" not in ob.data:
            continue
        m = refs(ob)
        if not m:
            continue
        gone = []
        for ln in m:
            L = ob.data.layers.get(ln)
            E = empty_of(ob, ln)
            if L is None:                            # the row was deleted: the picture goes too
                gone.append(ln)
                continue
            if str(m[ln]).startswith(SOUND_TAG):     # a sound: the eye mutes it, the opacity strip is its volume
                st = strip_of(scene, ob, ln)
                if st is not None:
                    if st.mute != bool(L.hide):
                        st.mute = bool(L.hide)
                    if abs(st.volume - L.opacity) > 1e-4:
                        st.volume = L.opacity
                if not L.lock:
                    L.lock = True
                continue
            if E is None:
                continue
            hide = bool(L.hide)
            if E.hide_viewport != hide:
                E.hide_viewport = hide
            if abs(E.color[3] - L.opacity) > 1e-4:
                E.color = (*E.color[:3], L.opacity)
            if not E.use_empty_image_alpha:
                E.use_empty_image_alpha = True
            dep = 'FRONT' if _front(ob, L) else 'BACK'
            if E.empty_image_depth != dep:
                E.empty_image_depth = dep
            if not E.hide_select:
                E.hide_select = True
            if not L.lock:
                L.lock = True
        for ln in gone:
            st = strip_of(scene, ob, ln)
            if st is not None:
                scene.sequence_editor.strips.remove(st)
            E = empty_of(ob, ln)
            m.pop(ln, None)
            if E is not None:
                img = E.data
                bpy.data.objects.remove(E)
                if img is not None and img.users == 0:
                    bpy.data.images.remove(img)
        if gone:
            _save(ob, m)


def _tick():
    try:
        sc = bpy.context.scene
        if sc is not None:
            sync(sc)
    except (ReferenceError, AttributeError, RuntimeError):
        pass
    return 0.2


# ---------------------------------------------------------------- operators
class BH_OT_reference_add(bpy.types.Operator):
    bl_idname = "bh.reference_add"
    bl_label = "Add Reference"
    bl_description = ("Add an image or a video to draw over, or a sound to time to: it gets its own row (eye, "
                      "opacity / volume), can't be picked or drawn on, and is never rendered")
    bl_options = {'REGISTER', 'UNDO'}
    kind: bpy.props.EnumProperty(items=[('IMAGE', "Image", "A picture to draw over"),
                                        ('VIDEO', "Video", "A video to draw over (its picture)"),
                                        ('SOUND', "Sound", "The sound of an audio file or of a video: a row with "
                                                           "its waveform, played in sync")],
                                 default='IMAGE', options={'SKIP_SAVE'})
    with_sound: bpy.props.BoolProperty(name="Also add its sound", default=False, options={'SKIP_SAVE'},
                                       description="A Video reference: add its soundtrack as a Sound reference too")
    filepath: bpy.props.StringProperty(subtype='FILE_PATH', options={'SKIP_SAVE'})
    filter_image: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    filter_movie: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    filter_sound: bpy.props.BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return core.get_character(context) is not None

    def invoke(self, context, event):
        self.filter_image = self.kind == 'IMAGE'
        self.filter_movie = self.kind in ('VIDEO', 'SOUND')
        self.filter_sound = self.kind == 'SOUND'
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        if self.kind == 'VIDEO':
            self.layout.prop(self, "with_sound")

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None or not self.filepath or not os.path.isfile(bpy.path.abspath(self.filepath)):
            self.report({'WARNING'}, "Pick a file")
            return {'CANCELLED'}
        extra = ""
        try:
            if self.kind == 'SOUND':
                name = add_sound(context, ob, self.filepath)
            else:
                name = add(context, ob, self.filepath)
                if self.kind == 'VIDEO' and self.with_sound:
                    try:
                        add_sound(context, ob, self.filepath)
                        extra = " + its sound"
                    except RuntimeError:
                        extra = " (it has no sound)"
        except RuntimeError as ex:
            self.report({'ERROR'}, f"Can't open it: {ex}")
            return {'CANCELLED'}
        try:
            from . import htimeline
            htimeline._st["dirty"] = True
        except (ImportError, AttributeError, KeyError):
            pass
        for a in context.screen.areas if context.screen else ():
            a.tag_redraw()
        self.report({'INFO'}, f"{name}{extra}: reference only, it is not rendered")
        return {'FINISHED'}


class BH_MT_reference_add(bpy.types.Menu):
    bl_idname = "BH_MT_reference_add"
    bl_label = "Add Reference"

    def draw(self, context):
        lay = self.layout
        lay.operator_context = 'INVOKE_DEFAULT'
        lay.operator("bh.reference_add", text="Image Reference", icon='FILE_IMAGE').kind = 'IMAGE'
        lay.operator("bh.reference_add", text="Video Reference", icon='FILE_MOVIE').kind = 'VIDEO'
        lay.operator("bh.reference_add", text="Sound Reference", icon='FILE_SOUND').kind = 'SOUND'


class BH_OT_reference_export_wav(bpy.types.Operator):
    bl_idname = "bh.reference_export_wav"
    bl_label = "Export WAV"
    bl_description = "Save this Sound reference as a WAV file"
    layer: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    filepath: bpy.props.StringProperty(subtype='FILE_PATH', options={'SKIP_SAVE'})
    filter_sound: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    check_existing: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        ob = core.get_character(context)
        st = strip_of(context.scene, ob, self.layer) if ob else None
        if st is None:
            return {'CANCELLED'}
        base = os.path.splitext(os.path.basename(st.sound.filepath))[0] or "sound"
        self.filepath = os.path.join(os.path.dirname(bpy.data.filepath) or os.path.expanduser("~"), base + ".wav")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        ob = core.get_character(context)
        st = strip_of(context.scene, ob, self.layer) if ob else None
        if st is None or not self.filepath:
            return {'CANCELLED'}
        fp = bpy.path.abspath(self.filepath)
        if not fp.lower().endswith(".wav"):
            fp += ".wav"
        try:
            export_wav(st, fp)
        except Exception as ex:                       # noqa: BLE001
            self.report({'ERROR'}, f"Couldn't write it: {ex}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Saved {os.path.basename(fp)}")
        return {'FINISHED'}


class BH_OT_reference_fit(bpy.types.Operator):
    bl_idname = "bh.reference_fit"
    bl_label = "Fit to Camera"
    bl_description = "Centre the reference in the camera frame, as big as fits"
    bl_options = {'REGISTER', 'UNDO'}
    layer: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        ob = core.get_character(context)
        E = empty_of(ob, self.layer) if ob else None
        if E is None:
            return {'CANCELLED'}
        fit(context.scene, ob, E)
        return {'FINISHED'}


class BH_OT_reference_remove(bpy.types.Operator):
    bl_idname = "bh.reference_remove"
    bl_label = "Remove Reference"
    bl_description = "Remove this reference (its row and its picture)"
    bl_options = {'REGISTER', 'UNDO'}
    layer: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        ob = core.get_character(context)
        if ob is None or self.layer not in refs(ob):
            return {'CANCELLED'}
        remove(ob, self.layer)
        try:
            from . import htimeline
            htimeline._st["dirty"] = True
        except (ImportError, AttributeError, KeyError):
            pass
        return {'FINISHED'}


def _offset_get(self):
    return int(self.get("bh_ref_offset", 0))


def _offset_set(self, v):
    self["bh_ref_offset"] = int(v)
    _set_video(bpy.context.scene, self)


def draw_props(layout, context, ob, L):
    """the reference part of the layer Properties popup"""
    col = layout.column()
    if is_sound(ob, L.name):
        st = strip_of(context.scene, ob, L.name)
        col.label(text=f"Sound · {L.name[len(PREFIX):] if L.name.startswith(PREFIX) else L.name}", icon='FILE_SOUND')
        if st is None:
            col.label(text="its sound strip is missing", icon='ERROR')
            col.operator("bh.reference_remove", text="Remove", icon='TRASH').layer = L.name
            return
        col.prop(L, "opacity", text="Volume", slider=True)
        col.label(text=os.path.basename(st.sound.filepath), icon='FILE_SOUND')
        col.prop(st, "frame_start", text="Starts at frame")
        col.prop(context.scene, "use_audio_scrub", text="Hear it while scrubbing")
        r = col.row(align=True)
        r.operator("bh.reference_export_wav", text="Export WAV", icon='EXPORT').layer = L.name
        r.operator("bh.reference_remove", text="Remove", icon='TRASH').layer = L.name
        col.label(text="The eye mutes it · playback follows the sound", icon='INFO')
        return
    E = empty_of(ob, L.name)
    col.label(text=f"Reference · {L.name[len(PREFIX):] if L.name.startswith(PREFIX) else L.name}", icon='IMAGE_REFERENCE')
    if E is None:
        col.label(text="its picture is missing", icon='ERROR')
        return
    col.prop(L, "opacity", text="Opacity", slider=True)
    if E.data is not None:
        col.label(text=os.path.basename(E.data.filepath), icon='FILE_MOVIE' if E.data.source == 'MOVIE' else 'FILE_IMAGE')
        if E.data.source == 'MOVIE':
            col.prop(E, "bh_ref_start", text="Starts at frame offset")
            col.label(text=f"{E.data.frame_duration} frames · its sound: + Reference > Sound", icon='INFO')
    col.separator()
    col.prop(E, "empty_display_size", text="Size")
    r = col.row(align=True)
    r.prop(E, "location", index=0, text="X")
    r.prop(E, "location", index=2, text="Z")
    r = col.row(align=True)
    r.operator("bh.reference_fit", icon='FULLSCREEN_ENTER').layer = L.name
    r.operator("bh.reference_remove", text="Remove", icon='TRASH').layer = L.name
    col.label(text="Top row: in front of the drawings · lower: behind them", icon='INFO')
    col.label(text="Reference only: it is not rendered", icon='RESTRICT_RENDER_ON')


classes = (BH_OT_reference_add, BH_MT_reference_add, BH_OT_reference_export_wav, BH_OT_reference_fit,
           BH_OT_reference_remove)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.bh_ref_start = bpy.props.IntProperty(
        name="Video Start", description="Shift the video in time (frames, from the scene start)",
        get=_offset_get, set=_offset_set)
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.5, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    try:
        del bpy.types.Object.bh_ref_start
    except AttributeError:
        pass
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
