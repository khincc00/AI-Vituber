# Ababa 2D bake

Makes `live2d-models/ababa2d/` (layers, faces, mouths, joints, `puppet.json`) from the 3D model.
Only needed to re-make the 2D puppet; the live app never loads these files.

1. Put the 3D model back where the bake page expects it:
   - `live2d-models/ababa/ababa.fbx` (from `VTUBER ASET/ababa-vtuber/source/ababa.rar`)
   - `live2d-models/ababa/textures/*.png` (from `VTUBER ASET/ababa-vtuber/textures/`)
   - `live2d-models/ababa/_bake.html` and `live2d-models/ababa/skirt.js` (from this folder)
   - `live2d-models/_three/` (this folder's `three/`)
2. Start the server and open Chrome with remote debugging on port 9333 at
   `http://localhost:12393/live2d-models/ababa/_bake.html`; wait until `window.__bake.done`.
3. `python save_bake.py live2d-models/ababa2d` (needs `websockets`; uses the debugging port).
4. Remove the copied files from `live2d-models/` again.
