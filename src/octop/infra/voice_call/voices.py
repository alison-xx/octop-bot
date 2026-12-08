"""Voices offered for calls, with the bundled preview clips.

Every id was checked against ``qwen-audio-3.1-realtime-flash`` on 2026-12-08 (some TTS voice
names are refused by the realtime model with ``invalid_value``); the clips were recorded from
that model saying the same line.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

PREVIEW_DIR = Path(__file__).with_name("previews")


@dataclass(frozen=True)
class Voice:
    id: str
    name_zh: str
    name_en: str
    style_zh: str
    style_en: str
    gender: Literal["female", "male"]
    language: Literal["zh", "en"]

    def public(self, locale: str) -> dict[str, str]:
        zh = locale == "zh"
        return {
            "id": self.id,
            "name": self.name_zh if zh else self.name_en,
            "style": self.style_zh if zh else self.style_en,
            "gender": self.gender,
            "language": self.language,
        }


VOICES: tuple[Voice, ...] = (
    Voice("longanqian_v3.1", "安倩", "Anqian", "亲切自然", "Warm and natural", "female", "zh"),
    Voice("longanhuan_v3.1", "安欢", "Anhuan", "活泼开朗", "Bright and lively", "female", "zh"),
    Voice("longanlingxin_v3.1", "灵心", "Lingxin", "温柔陪伴", "Gentle companion", "female", "zh"),
    Voice("longanfengyue_v3.1", "风悦", "Fengyue", "舒缓治愈", "Calm and soothing", "female", "zh"),
    Voice(
        "xiaxiaochen_v3.1", "夏小晨", "Xiaochen", "清甜少女", "Sweet and youthful", "female", "zh"
    ),
    Voice(
        "longanyuanfei_v3.1", "贵妃", "Guifei", "傲娇俏皮", "Playful and haughty", "female", "zh"
    ),
    Voice("xunanchuan_v3.1", "南川", "Nanchuan", "磁性低沉", "Deep and magnetic", "male", "zh"),
    Voice("longanlang_v3.1", "安朗", "Anlang", "沉稳可靠", "Steady and reliable", "male", "zh"),
    Voice("longanyang_v3.1", "安洋", "Anyang", "阳光少年", "Sunny and young", "male", "zh"),
    Voice("libai_v3.1", "李白", "Li Bai", "诗仙豪放", "Poet, bold and free", "male", "zh"),
    Voice("Emily_v3.1", "Emily", "Emily", "英式英语", "British English", "female", "en"),
    Voice("Andy_v3.1", "Andy", "Andy", "美式英语", "American English", "male", "en"),
)
DEFAULT_VOICE = VOICES[0].id
_BY_ID = {voice.id: voice for voice in VOICES}


def get_voice(voice_id: str | None) -> Voice | None:
    return _BY_ID.get(voice_id or "")


def preview_path(voice_id: str) -> Path | None:
    voice = _BY_ID.get(voice_id)
    if voice is None:
        return None
    # Build the path from the catalog's own id, never from the request value.
    path = PREVIEW_DIR / f"{voice.id}.m4a"
    return path if path.is_file() else None
