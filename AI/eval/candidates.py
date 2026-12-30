"""장소별 후보 사고유형 (Training 라벨 기준) + 장소 표기 (원본 어댑터 / VLM 시스템 공통)"""
from collections import defaultdict

from eval.dataset import load_labels

# 장소 폴더 -> 사고유형 표와 같은 표기
PLACE_TEXT = {
    "사거리교차로(신호등있음)": "사거리교차로(신호등 있음)",
    "사거리교차로(신호등없음)": "사거리교차로(신호등 없음)",
    "고속도로(자동차전용도로)포함": "고속도로(자동차 전용도로)",
    "주차장(또는차도가아닌장소)": "주차장(또는 차도가 아닌 장소)",
    "T자형교차로": "T자형 교차로",
    "직선도로": "직선 도로",
}

_place_types = None


def place_text(place_folder: str) -> str:
    return PLACE_TEXT.get(place_folder, place_folder)


def place_candidates(place_folder: str) -> set[int]:
    """Training 라벨에서 해당 장소에 등장한 사고유형"""
    global _place_types
    if _place_types is None:
        _place_types = defaultdict(set)
        for r in load_labels():
            if r["split"] == "train":
                _place_types[r["place_folder"]].add(int(r["accident_type"]))
    return _place_types[place_folder]