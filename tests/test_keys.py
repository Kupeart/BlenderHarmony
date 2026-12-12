import bpy, addon_utils
addon_utils.enable("bl_ext.user_default.blender_harmony", default_set=True)
kc=bpy.context.window_manager.keyconfigs.addon
ok = kc is None or any(k.idname=="bh.select_shape" for km in kc.keymaps for k in km.keymap_items)
ok = ok and any(k.idname=="grease_pencil.pen" and k.alt and k.properties.insert_point for km in kc.keymaps for k in km.keymap_items)
ok = ok and any(k.idname=='bh.shape_tool' and k.type=='Q' and k.value=='PRESS' and k.properties.tool=='TOGGLE' for km in kc.keymaps for k in km.keymap_items)
print("ops registered:", hasattr(bpy.types,"BH_OT_animate_hover"), hasattr(bpy.types,"BH_OT_select_shape"))
print("RESULT:", "ALL PASS" if ok and hasattr(bpy.types,"BH_OT_select_shape") else "FAIL", "(keyconfig available:", kc is not None, ")")
