# -*- coding: utf-8 -*-
"""提示词库（内置示例 + 用户保存）。"""
import json
import threading

from .config import UI_DIR
from .utils import atomic_write_text


PROMPTS_FILE = UI_DIR / "prompts.json"
PROMPTS_LOCK = threading.Lock()


def _ref_text(scene):
    if scene == "beach":
        where = "stands barefoot on wet sand at the edge of the sea, gentle waves washing in behind him under a warm golden-hour sky"
        amb = "Waves crash softly on the shore, seagulls call in the distance, and wind brushes across the microphone."
        summary = "[reference generation] A live seaside performance clip of <Subject 1> singing on a beach at golden hour while ocean waves roll behind him."
        lines = ["海风很舒服，这首歌送给你们。", "夕阳快落山了，我们一起唱吧。", "谢谢你们，下次再见。"]
        shot = "Medium shot at 35mm handheld documentary framing"
    else:
        where = "stands center stage in a dark arena, blue and violet light bars glowing behind him"
        amb = "Low crowd cheers and soft stage ambience fill the room, distant applause with subtle arena reverb."
        summary = "[reference generation] A live concert clip of <Subject 1> performing on stage, singing into a handheld black microphone under dark stage lighting with blue and purple beams."
        lines = ["谢谢大家今天来到这里，这首歌送给你们。", "让我们一起把今晚唱到最后。", "谢谢你们，下次再见。"]
        shot = "Medium shot at 35mm documentary framing"
    defs = '<Subject 1>: The male singer from <Picture 1>, keeping his exact face, eyes, eyebrows, nose, lips, skin tone, short black hair, white printed T-shirt with "Evolution" lettering, white pants, white wristband glove on his right hand, and in-ear monitor.'
    ret = "<Subject 1> (throughout [Shot 1]): face, identity, hairstyle, white T-shirt, white pants, wristband and microphone — fully_preserved from <Picture 1>."
    def seg(say):
        return (f"subject_definitions:\n{defs}\n\nsummary:\n{summary}\n\nretention_analysis:\n{ret}\n\n"
                f"detailed_description:\n[Shot 1] {shot}, <Subject 1> {where}. He holds the black microphone close to his mouth, "
                f"sways his shoulders lightly to the rhythm, and sings warmly into the mic: <d>[Chinese] {say}</d> {amb}\n\n"
                f"non_diegetic_music: N/A")
    return "\n ||\n".join(seg(x) for x in lines)


def _plain_text(scene):
    if scene == "beach":
        return ("A male singer in a white printed T-shirt and white pants stands on a beach at golden hour, holding a black microphone "
                "and singing warmly to the camera. Handheld 35mm documentary framing, gentle ocean waves behind him, sea breeze in his hair, "
                "soft warm sunset light. Ambient sound of waves, seagulls and wind.")
    return ("A male singer in a white printed T-shirt and white pants performs on a dark concert stage under blue and purple light beams, "
            "holding a black microphone and singing to the camera. Handheld 35mm documentary framing, subtle crowd ambience and reverb.")


def _ref_duo_text():
    defs = ("<Subject 1>: The first person from <Picture 1>, keeping exact face, hairstyle and outfit.\n"
            "<Subject 2>: The second person from <Picture 2>, keeping exact face, hairstyle and outfit.")
    summary = "[reference generation] A live seaside performance clip of <Subject 1> and <Subject 2> singing together on a beach at golden hour while ocean waves roll behind them."
    ret = ("<Subject 1> (throughout [Shot 1]): face, identity, hairstyle and outfit — fully_preserved from <Picture 1>.\n"
           "<Subject 2> (throughout [Shot 1]): face, identity, hairstyle and outfit — fully_preserved from <Picture 2>.")
    lines = ["海风很舒服，这首歌送给你们。", "夕阳快落山了，我们一起唱吧。", "谢谢你们，下次再见。"]
    def seg(say):
        return (f"subject_definitions:\n{defs}\n\nsummary:\n{summary}\n\nretention_analysis:\n{ret}\n\n"
                f"detailed_description:\n[Shot 1] Medium shot at 35mm handheld documentary framing, <Subject 1> and <Subject 2> "
                f"stand side by side on wet sand at the edge of the sea, gentle waves washing in behind them under a warm golden-hour sky, "
                f"sea breeze ruffling their hair. They hold black microphones close to their mouths, glance at each other with a smile, "
                f"sway lightly to the rhythm and sing warmly together: <d>[Chinese] {say}</d> "
                f"Waves crash softly on the shore, seagulls call in the distance, and wind brushes across the microphones.\n\n"
                f"non_diegetic_music: N/A")
    return "\n ||\n".join(seg(x) for x in lines)


def _default_prompts():
    return [
        {"id": "builtin_ref_beach", "name": "海边唱歌（人物参考）", "mode": "ref", "text": _ref_text("beach")},
        {"id": "builtin_ref_stage", "name": "舞台唱歌（人物参考）", "mode": "ref", "text": _ref_text("stage")},
        {"id": "builtin_ref_duo", "name": "双人合唱（多人物参考）", "mode": "ref", "text": _ref_duo_text()},
        {"id": "builtin_i2v_beach", "name": "海边唱歌（首帧图生视频）", "mode": "i2v", "text": _plain_text("beach")},
        {"id": "builtin_t2v_stage", "name": "舞台唱歌（文生视频）", "mode": "t2v", "text": _plain_text("stage")},
    ]


def load_prompts():
    if not PROMPTS_FILE.exists():
        items = _default_prompts()
        save_prompts(items)
        return items
    try:
        data = json.loads(PROMPTS_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            data = _default_prompts()
        if not any(p.get("id") == "builtin_ref_duo" for p in data):
            data.append({"id": "builtin_ref_duo", "name": "双人合唱（多人物参考）", "mode": "ref", "text": _ref_duo_text()})
            save_prompts(data)
        return data
    except Exception:
        return _default_prompts()


def save_prompts(items):
    atomic_write_text(PROMPTS_FILE, json.dumps(items, ensure_ascii=False, indent=2))
