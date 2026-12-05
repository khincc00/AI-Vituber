"""Install the BatGirl Live2D model into live2d-models/BatGirl/runtime.

BatGirl ships without motions and with empty EyeBlink/LipSync groups, so this
script:
  - copies moc3 / physics / cdi and the original expressions,
  - scales the 8192px textures down to 4096px (lighter for the browser/OBS),
  - adds a few extra expressions built from the model's own parameters
    (Neutral, Smile, Smirk, Pout, Shy),
  - generates motions (Idle, gestures, Talk, Dance, Jump, Sing, Wave, Magic),
  - writes BatGirl.model3.json with EyeBlink + LipSync filled in.

Usage: python scripts/build_batgirl_model.py "<path to BatGirlVtuber folder>"
"""

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(sys.argv[1] if len(sys.argv) > 1 else
           "/Users/khincc/Documents/WEBSITE BUILD/VTUBER ASET/BatGirlVtuber")
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "live2d-models" / "BatGirl" / "runtime"
FPS = 30

# ---------------------------------------------------------------- expressions
# Order matters: model_dict.json emotionMap uses these indices.
EXPRESSIONS = [
    ("Neutral", None, []),
    ("Smile", None, [("ParamEyeLSmile", 1), ("ParamEyeRSmile", 1),
                     ("ParamMouthForm", 1), ("ParamCheek", 0.6)]),
    ("Smirk", None, [("ParamMouthForm", 0.7), ("MouthX", 0.6),
                     ("ParamEyeROpen", -0.35), ("ParamBrowLY", 0.5),
                     ("ParamBrowRY", -0.3)]),
    ("Question", "Question.exp3.json", None),
    ("Confused", "Confused.exp3.json", None),
    ("Depressed", "Depressed.exp3.json", None),
    ("Pout", None, [("CheekPuff", 1), ("MouthPucker", 1),
                    ("ParamBrowLAngle", 0.5), ("ParamBrowRAngle", 0.5),
                    ("ParamCheek", 0.5)]),
    ("Shy", None, [("ParamCheek", 1), ("ParamEyeLSmile", 0.6),
                   ("ParamEyeRSmile", 0.6), ("ParamMouthForm", 0.4),
                   ("ParamEyeBallY", -0.6), ("ParamAngleY", -8)]),
    ("Shocked", "Shocked.exp3.json", None),
    ("Mad", "Mad.exp3.json", None),
    ("Hearteyes", "Hearteyes.exp3.json", None),
    ("Heartbox", "Heartbox.exp3.json", None),
]


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent="\t", ensure_ascii=False))


def build_expressions():
    refs = []
    for name, src_file, params in EXPRESSIONS:
        dest = OUT / "expressions" / f"{name}.exp3.json"
        if src_file:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SRC / src_file, dest)
        else:
            write_json(dest, {
                "Type": "Live2D Expression",
                "FadeInTime": 0.3,
                "FadeOutTime": 0.3,
                "Parameters": [{"Id": i, "Value": v, "Blend": "Add"} for i, v in params],
            })
        refs.append({"Name": name, "File": f"expressions/{name}.exp3.json"})
    return refs


# -------------------------------------------------------------------- motions
def ease(x):
    """0..1 envelope that fades in and out so motions blend smoothly."""
    return min(1.0, x / 0.15, (1 - x) / 0.15) if 0 < x < 1 else 0.0


# Motion values are absolute in Cubism, and the last value stays after the
# motion ends. Curves are written as offsets from these defaults so every
# motion starts and ends at the rest pose (eyes open).
DEFAULTS = {"ParamEyeLOpen": 1.0, "ParamEyeROpen": 1.0}


def blink(times, width=0.18):
    """Offset curve that closes the eyes briefly at the given times (seconds)."""
    def f(t, p):
        for c in times:
            d = abs(t - c)
            if d < width / 2:
                return -(1 - d / (width / 2))
        return 0.0
    return f


def motion(duration, curves, loop=False, fade_in=0.3, fade_out=0.5, envelope=True):
    """curves: {param_id: f(t, p)} offsets from DEFAULTS; t seconds, p progress 0..1."""
    frames = int(round(duration * FPS))
    out, segs, pts = [], 0, 0
    for pid, fn in curves.items():
        data = []
        for f in range(frames + 1):
            t = f / FPS
            p = t / duration
            v = fn(t, p) * (1.0 if loop or not envelope else ease(p))
            v = round(DEFAULTS.get(pid, 0.0) + v, 4)
            if f == 0:
                data += [0.0, v]
            else:
                data += [0, round(t, 4), v]
        out.append({"Target": "Parameter", "Id": pid, "Segments": data})
        segs += frames
        pts += frames + 1
    return {
        "Version": 3,
        "Meta": {
            "Duration": duration, "Fps": FPS,
            "FadeInTime": fade_in, "FadeOutTime": fade_out,
            "Loop": loop, "AreBeziersRestricted": True,
            "CurveCount": len(out), "TotalSegmentCount": segs,
            "TotalPointCount": pts, "UserDataCount": 0, "TotalUserDataSize": 0,
        },
        "Curves": out,
    }


S = math.sin
TAU = 2 * math.pi


def build_motions():
    m = {}
    # Idle: slow, seamless loop (all curves are whole periods of 6s).
    m["idle"] = motion(6.0, {
        "ParamAngleX": lambda t, p: 6 * S(TAU * p),
        "ParamAngleZ": lambda t, p: 3 * S(TAU * p + 1),
        "ParamAngleY": lambda t, p: 2 * S(2 * TAU * p),
        "ParamBodyAngleX": lambda t, p: 2 * S(TAU * p + 0.5),
        "ParamBodyAngleZ": lambda t, p: 1.5 * S(TAU * p + 2),
        "ParamEyeBallX": lambda t, p: 0.25 * S(TAU * p),
        "ParamEyeLOpen": blink([1.8, 4.6]),
        "ParamEyeROpen": blink([1.8, 4.6]),
    }, loop=True, fade_in=0.5, fade_out=0.5)

    # Talk: nods and head tilts.
    m["talk_01"] = motion(3.0, {
        "ParamEyeLOpen": blink([1.6]),
        "ParamEyeROpen": blink([1.6]),
        "ParamAngleY": lambda t, p: 8 * S(TAU * 2 * p),
        "ParamAngleZ": lambda t, p: 5 * S(TAU * p),
        "ParamBodyAngleX": lambda t, p: 3 * S(TAU * p),
    })
    m["talk_02"] = motion(3.0, {
        "ParamEyeLOpen": blink([1.6]),
        "ParamEyeROpen": blink([1.6]),
        "ParamAngleX": lambda t, p: 12 * S(TAU * p),
        "ParamAngleY": lambda t, p: 5 * S(TAU * 3 * p),
        "ParamBodyAngleZ": lambda t, p: -4 * S(TAU * p),
        "ParamBrowLY": lambda t, p: 0.4 * S(TAU * 2 * p),
        "ParamBrowRY": lambda t, p: 0.4 * S(TAU * 2 * p),
    })
    m["talk_03"] = motion(3.0, {
        "ParamEyeLOpen": blink([1.6]),
        "ParamEyeROpen": blink([1.6]),
        "ParamAngleZ": lambda t, p: 12 * S(math.pi * p),
        "ParamAngleY": lambda t, p: 6 * S(TAU * 2 * p),
        "ParamBodyAngleX": lambda t, p: -5 * S(math.pi * p),
        "ParamEyeLSmile": lambda t, p: 0.6 * S(math.pi * p),
        "ParamEyeRSmile": lambda t, p: 0.6 * S(math.pi * p),
    })

    # Big gestures (last 3 of the "" group are used for happy moments).
    m["special_01"] = motion(2.5, {  # happy bounce
        "ParamBodyAngleY": lambda t, p: 8 * abs(S(TAU * 2 * p)),
        "ParamAngleY": lambda t, p: 10 * abs(S(TAU * 2 * p)),
        "ParamAngleZ": lambda t, p: 8 * S(TAU * p),
        "ParamEyeLSmile": lambda t, p: 1,
        "ParamEyeRSmile": lambda t, p: 1,
        "ParamMouthForm": lambda t, p: 1,
    })
    m["special_02"] = motion(2.5, {  # cute tilt + wink
        "ParamAngleZ": lambda t, p: 18 * S(math.pi * p),
        "ParamBodyAngleZ": lambda t, p: 7 * S(math.pi * p),
        "ParamEyeLOpen": lambda t, p: -1 if 0.35 < p < 0.6 else 0,
        "ParamEyeRSmile": lambda t, p: 0.8,
        "ParamMouthForm": lambda t, p: 1,
        "ParamCheek": lambda t, p: 0.7,
    })
    m["special_03"] = motion(2.5, {  # shy look away
        "ParamAngleX": lambda t, p: -20 * S(math.pi * p),
        "ParamAngleY": lambda t, p: -10 * S(math.pi * p),
        "ParamEyeBallX": lambda t, p: 0.8 * S(math.pi * p),
        "ParamEyeBallY": lambda t, p: -0.5 * S(math.pi * p),
        "ParamCheek": lambda t, p: 1,
        "ParamBodyAngleX": lambda t, p: -6 * S(math.pi * p),
    })

    # Actions triggered by [dance] [jump] [sing] [wave] [magic].
    m["dance"] = motion(4.0, {
        "ParamBodyAngleX": lambda t, p: 10 * S(TAU * 4 * p),
        "ParamBodyAngleZ": lambda t, p: 10 * S(TAU * 2 * p),
        "ParamBodyAngleY": lambda t, p: 8 * abs(S(TAU * 4 * p)),
        "ParamAngleX": lambda t, p: -15 * S(TAU * 4 * p),
        "ParamAngleZ": lambda t, p: 15 * S(TAU * 2 * p + 0.6),
        "ParamAngleY": lambda t, p: 8 * abs(S(TAU * 4 * p)),
        "ParamEyeLSmile": lambda t, p: 1,
        "ParamEyeRSmile": lambda t, p: 1,
        "ParamMouthForm": lambda t, p: 1,
    }, fade_in=0.3, fade_out=0.5)
    m["jump"] = motion(2.0, {
        "ParamBodyAngleY": lambda t, p: 10 * abs(S(TAU * 3 * p)),
        "ParamAngleY": lambda t, p: 20 * abs(S(TAU * 3 * p)) - 5,
        "ParamAngleZ": lambda t, p: 6 * S(TAU * 3 * p),
        "ParamBrowLY": lambda t, p: 1,
        "ParamBrowRY": lambda t, p: 1,
        "ParamMouthForm": lambda t, p: 1,
    }, fade_in=0.2, fade_out=0.3)
    m["sing"] = motion(5.0, {
        "ParamAngleZ": lambda t, p: 12 * S(TAU * 2 * p),
        "ParamAngleX": lambda t, p: 8 * S(TAU * p),
        "ParamAngleY": lambda t, p: 8,
        "ParamBodyAngleZ": lambda t, p: 6 * S(TAU * 2 * p),
        "ParamEyeLOpen": lambda t, p: -0.6,
        "ParamEyeROpen": lambda t, p: -0.6,
        "ParamEyeLSmile": lambda t, p: 1,
        "ParamEyeRSmile": lambda t, p: 1,
        "ParamMouthForm": lambda t, p: 1,
    }, fade_in=0.5, fade_out=0.8)
    m["wave"] = motion(3.0, {  # no arms on this rig: greeting with head + wink
        "ParamAngleZ": lambda t, p: 15 * S(TAU * 3 * p),
        "ParamBodyAngleZ": lambda t, p: 6 * S(TAU * 3 * p),
        "ParamAngleX": lambda t, p: 10 * S(math.pi * p),
        "ParamEyeROpen": lambda t, p: -1 if 0.4 < p < 0.65 else 0,
        "ParamEyeLSmile": lambda t, p: 1,
        "ParamEyeRSmile": lambda t, p: 1,
        "ParamMouthForm": lambda t, p: 1,
    })
    m["magic_01"] = motion(2.5, {  # heart box pops up
        "Paramheartbox": lambda t, p: 1,
        "ParamAngleZ": lambda t, p: 10 * S(math.pi * p),
        "ParamBodyAngleY": lambda t, p: 6 * S(math.pi * p),
        "ParamMouthForm": lambda t, p: 1,
    }, fade_in=0.25, fade_out=0.25)
    m["magic_02"] = motion(2.5, {  # heart eyes
        "ParamHeartEyes": lambda t, p: 1,
        "Paramsmalleyes": lambda t, p: 1,
        "ParamCheek": lambda t, p: 1,
        "ParamAngleY": lambda t, p: 8 * S(TAU * 2 * p),
        "ParamAngleZ": lambda t, p: -10 * S(math.pi * p),
    }, fade_in=0.25, fade_out=0.25)
    m["magic_03"] = motion(2.5, {  # spin + sparkle eyes
        "ParamAngleX": lambda t, p: 25 * S(TAU * p),
        "ParamAngleZ": lambda t, p: 20 * S(TAU * p + math.pi / 2),
        "ParamBodyAngleX": lambda t, p: 10 * S(TAU * p),
        "ParamBodyAngleZ": lambda t, p: 10 * S(TAU * p + math.pi / 2),
        "Paramsmalleyes": lambda t, p: 1,
        "ParamMouthForm": lambda t, p: 1,
    }, fade_in=0.25, fade_out=0.25)

    # Emotion motions: live_motion.js plays group "Exp_<expression name>" when
    # the AI's [emotion] tag sets that expression, so the body matches the words.
    m["emo_smirk"] = motion(2.5, {  # cocky head tilt, chin up
        "ParamAngleZ": lambda t, p: -12 * S(math.pi * p),
        "ParamAngleY": lambda t, p: 8 * S(math.pi * p),
        "ParamAngleX": lambda t, p: 8 * S(math.pi * p),
        "ParamBodyAngleZ": lambda t, p: -4 * S(math.pi * p),
    })
    m["emo_think"] = motion(3.0, {  # tilt, eyes up to the side
        "ParamAngleZ": lambda t, p: 15 * S(math.pi * p),
        "ParamAngleX": lambda t, p: 10 * S(math.pi * p),
        "ParamEyeBallX": lambda t, p: 0.7 * S(math.pi * p),
        "ParamEyeBallY": lambda t, p: 0.7 * S(math.pi * p),
        "ParamBodyAngleZ": lambda t, p: 4 * S(math.pi * p),
    })
    m["emo_confused"] = motion(2.5, {  # tilt one way, then the other
        "ParamAngleZ": lambda t, p: 15 * S(TAU * p),
        "ParamAngleX": lambda t, p: -8 * S(TAU * p),
        "ParamBodyAngleZ": lambda t, p: 4 * S(TAU * p),
    })
    m["emo_sad"] = motion(3.5, {  # head down, slow sway
        "ParamAngleY": lambda t, p: -18,
        "ParamAngleZ": lambda t, p: 5 * S(TAU * p),
        "ParamBodyAngleY": lambda t, p: -6,
        "ParamEyeBallY": lambda t, p: -0.6,
    })
    m["emo_pout"] = motion(2.5, {  # turn away, huff
        "ParamAngleX": lambda t, p: -22 * S(math.pi * p),
        "ParamAngleY": lambda t, p: 6 * S(math.pi * p),
        "ParamBodyAngleX": lambda t, p: -8 * S(math.pi * p),
        "ParamEyeBallX": lambda t, p: 0.8 * S(math.pi * p),
    })
    m["emo_shocked"] = motion(2.0, {  # quick recoil, then settle
        "ParamBodyAngleY": lambda t, p: -10 * math.exp(-4 * p),
        "ParamAngleY": lambda t, p: 15 * math.exp(-4 * p),
        "ParamAngleZ": lambda t, p: 4 * S(TAU * 4 * p) * math.exp(-3 * p),
        "ParamBrowLY": lambda t, p: 1,
        "ParamBrowRY": lambda t, p: 1,
    }, fade_in=0.1, fade_out=0.4)
    m["emo_mad"] = motion(2.5, {  # head shake, lean in
        "ParamAngleX": lambda t, p: 18 * S(TAU * 3 * p),
        "ParamAngleY": lambda t, p: -6,
        "ParamBodyAngleY": lambda t, p: 6,
        "ParamBodyAngleX": lambda t, p: 4 * S(TAU * 3 * p),
    }, fade_in=0.15)

    for name, data in m.items():
        write_json(OUT / "motions" / f"{name}.motion3.json", data)

    def ref(name, fi=0.3, fo=0.5):
        return {"File": f"motions/{name}.motion3.json", "FadeInTime": fi, "FadeOutTime": fo}

    # Order matters for live_motion.js: first non-Idle group = random gestures,
    # its last 3 entries are the big ones.
    return {
        "Idle": [ref("idle", 0.5, 0.5)],
        "": [ref("talk_01"), ref("talk_02"), ref("talk_03"),
             ref("special_01"), ref("special_02"), ref("special_03")],
        "Talk": [ref("talk_01"), ref("talk_02"), ref("talk_03")],
        "Dance": [ref("dance")],
        "Jump": [ref("jump", 0.2, 0.3)],
        "Sing": [ref("sing", 0.5, 0.8)],
        "Wave": [ref("wave")],
        "Magic": [ref("magic_01", 0.25, 0.25), ref("magic_02", 0.25, 0.25),
                  ref("magic_03", 0.25, 0.25)],
        "Exp_Neutral": [ref("talk_01"), ref("talk_02"), ref("talk_03")],
        "Exp_Smile": [ref("special_01"), ref("talk_03")],
        "Exp_Smirk": [ref("emo_smirk")],
        "Exp_Question": [ref("emo_think")],
        "Exp_Confused": [ref("emo_confused")],
        "Exp_Depressed": [ref("emo_sad", 0.5, 0.8)],
        "Exp_Pout": [ref("emo_pout")],
        "Exp_Shy": [ref("special_03")],
        "Exp_Shocked": [ref("emo_shocked", 0.1, 0.4)],
        "Exp_Mad": [ref("emo_mad", 0.15, 0.5)],
        "Exp_Hearteyes": [ref("special_02"), ref("magic_02", 0.25, 0.25)],
        "Exp_Heartbox": [ref("magic_01", 0.25, 0.25)],
    }


# ------------------------------------------------------------------- textures
def build_textures():
    tex_dir = OUT / "BatGirl.4096"
    tex_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for src in sorted((SRC / "BatGirl.8192").glob("texture_*.png")):
        dest = tex_dir / src.name
        subprocess.run(["sips", "-Z", "4096", str(src), "--out", str(dest)],
                       check=True, capture_output=True)
        names.append(f"BatGirl.4096/{src.name}")
    return names


def main():
    if not (SRC / "BatGirl.moc3").exists():
        sys.exit(f"BatGirl.moc3 not found in {SRC}")
    OUT.mkdir(parents=True, exist_ok=True)
    for f in ("BatGirl.moc3", "BatGirl.physics3.json", "BatGirl.cdi3.json"):
        shutil.copy2(SRC / f, OUT / f)
    model = {
        "Version": 3,
        "FileReferences": {
            "Moc": "BatGirl.moc3",
            "Textures": build_textures(),
            "Physics": "BatGirl.physics3.json",
            "DisplayInfo": "BatGirl.cdi3.json",
            "Expressions": build_expressions(),
            "Motions": build_motions(),
        },
        "Groups": [
            {"Target": "Parameter", "Name": "EyeBlink",
             "Ids": ["ParamEyeLOpen", "ParamEyeROpen"]},
            {"Target": "Parameter", "Name": "LipSync", "Ids": ["ParamMouthOpenY"]},
        ],
    }
    write_json(OUT / "BatGirl.model3.json", model)
    thumb = SRC / "thumbnail-vtuber-bat-girlv12.png"
    if thumb.exists():
        shutil.copy2(thumb, ROOT / "avatars" / "batgirl.png")
    print("BatGirl model written to", OUT)


if __name__ == "__main__":
    main()
