"""
Patch the prebuilt frontend bundle (frontend/assets/main-*.js) for Khin Studio.

1. Caption (subtitle) is OFF by default. It turns on only when the page sets
   window.__khinCaption = true, and window.__khinSetCaption(bool) toggles it live.
2. Overlay layout: when the page sets window.__khinOverlay = true (the /live page),
   only the Live2D canvas (full window) and the caption are drawn: no sidebar,
   footer, background or status badge. Used for OBS and the studio preview.

Safe to run more than once. Run again after a frontend update (uv run upgrade.py).
    uv run python scripts/patch_frontend_overlay.py
"""

import glob
import shutil
import sys

PATCHES = [
    (
        "caption off by default",
        "[a,_]=reactExports.useState(!0),$=reactExports.useMemo(()=>({subtitleText:o,setSubtitleText:s,showSubtitle:a,setShowSubtitle:_})",
        "[a,_]=reactExports.useState(()=>window.__khinCaption===!0),__khinCap=(window.__khinSetCaption=_),$=reactExports.useMemo(()=>({subtitleText:o,setSubtitleText:s,showSubtitle:a,setShowSubtitle:_})",
    ),
    (
        "overlay layout",
        'it={...tt,top:0,left:0,width:"100vw",height:"100vh",zIndex:15};return jsxRuntimeExports.jsxs(',
        'it={...tt,top:0,left:0,width:"100vw",height:"100vh",zIndex:15};'
        "if(window.__khinOverlay)return jsxRuntimeExports.jsxs(jsxRuntimeExports.Fragment,{children:["
        'jsxRuntimeExports.jsx(Box,{ref:_e,...it,position:"fixed",zIndex:1,children:jsxRuntimeExports.jsx(Live2D,{})}),'
        'jsxRuntimeExports.jsx(Box,{id:"khin-caption",position:"fixed",bottom:"7%",left:"50%",transform:"translateX(-50%)",zIndex:10,width:"86%",children:jsxRuntimeExports.jsx(Subtitle,{})})'
        "]});"
        "return jsxRuntimeExports.jsxs(",
    ),
]


def main() -> int:
    files = [f for f in glob.glob("frontend/assets/main-*.js") if not f.endswith(".bak")]
    if len(files) != 1:
        print(f"Expected one frontend/assets/main-*.js, found: {files}")
        return 1
    path = files[0]
    src = open(path, encoding="utf-8").read()
    changed = False
    for name, old, new in PATCHES:
        if new in src:
            print(f"[ok] {name}: already patched")
            continue
        if src.count(old) != 1:
            print(f"[!!] {name}: pattern found {src.count(old)} times, frontend changed? not patched")
            return 1
        src = src.replace(old, new, 1)
        changed = True
        print(f"[ok] {name}: patched")
    if changed:
        backup = path + ".bak-sebelum-studio"
        try:
            open(backup, "x").close()
            shutil.copyfile(path, backup)
            print(f"backup: {backup}")
        except FileExistsError:
            pass
        open(path, "w", encoding="utf-8").write(src)
    return 0


if __name__ == "__main__":
    sys.exit(main())
