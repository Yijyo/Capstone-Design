"""
4단계: 비전 모델(VLM) 사고유형 선택 시스템 (방법 A)

영상 -> 프레임 n장 -> VLM 에 [장소, 시점, 장소별 후보 사고유형 목록] 전달
-> 관찰(observations) 먼저 작성 -> 후보 중 사고유형 선택 (JSON 스키마로 후보 번호만 허용)
-> 1위 유형의 표 과실비율 = 예측

- 과실비율은 모델에게 보여주지 않음 (숫자가 아니라 상황으로 고르도록)
- 후보 = Training 에서 해당 장소에 등장한 유형 (3-4 와 같은 후보 -> 공정 비교)
- 프롬프트/로직을 바꾸면 PROMPT_VERSION 을 올릴 것 (설정 지문이 바뀌어 자동 재실행)
"""
import json
import os
import time

import ollama
from dotenv import load_dotenv

from eval.candidates import place_candidates, place_text
from eval.frames import extract
from eval.labels import AI_DIR

load_dotenv(AI_DIR / ".env")
_client = ollama.Client(host=os.getenv("OLLAMA_HOST", "http://localhost:11434"))

PROMPT_VERSION = 1
DEFAULTS = {
    "model": "gemma4:31b",
    "n_frames": 8,
    "start": 1.0,
    "end": 5.5,
    "max_side": 1024,
    "think": False,
}

DIRECTIONS = ["맞은편", "왼쪽 측면", "오른쪽 측면", "뒤", "앞", "불명"]


def build_prompt(row: dict, cands: list[int], types: dict, n_frames: int) -> str:
    if row["point_of_view"] == "1":
        view = ("1인칭 블랙박스 영상입니다. 영상을 찍은 차량(카메라 차량)이 B 차량이고, "
                "카메라 차량과 충돌한 상대 차량이 A 차량입니다.")
    else:
        view = ("3인칭(CCTV 등) 영상입니다. 충돌한 두 차량 중, 후보 설명에서 앞쪽에 나오는 행동을 한 차량이 A, "
                "뒤쪽에 나오는 행동을 한 차량이 B입니다.")
    cand_lines = "\n".join(f"[{t}] {types[t]['description']}" for t in cands)
    return f"""당신은 교통사고 영상 분석가입니다.
            이미지 {n_frames}장은 한 사고 영상에서 시간 순서대로 뽑은 프레임입니다. 각 이미지 왼쪽 위에 순서와 시각이 표시되어 있고, 충돌은 약 4.5~5.5초 사이에 일어납니다.

            사고 장소: {place_text(row["place_folder"])}
            시점: {view}

            후보 사고유형 (각 설명은 '장소 / 장소 특징 / A 차량 행동 / B 차량 행동' 순서로 이어져 있습니다):
            {cand_lines}

            다음 순서로 답하세요.
            1. observations: 프레임에서 실제로 보이는 것만 적으세요. 보이지 않거나 확실하지 않으면 "불명"이라고 적으세요.
            - vehicle_a_action / vehicle_b_action: 충돌 직전 각 차량의 행동 (예: 직진, 좌회전, 우회전, 차로변경, 후진, 정차)
            - a_from_b: B 차량 기준으로 A 차량이 다가온 방향
            - signal: 신호등이 보이면 B 차량 진행 방향 신호 색, 아니면 "불명"
            - collision: 충돌 순간 두 차량의 위치와 부딪힌 부위
            2. type_id: 관찰과 가장 잘 맞는 후보 번호 하나
            3. top3: 가능성 높은 순서로 후보 번호 3개 (첫 번째는 type_id 와 같게)
            4. confidence: 확신 정도 (상/중/하)"""


def build_schema(cands: list[int]) -> dict:
    """JSON 스키마: 사고유형은 후보 번호만 허용"""
    obs = {
        "vehicle_a_action": {"type": "string"},
        "vehicle_b_action": {"type": "string"},
        "a_from_b": {"type": "string", "enum": DIRECTIONS},
        "signal": {"type": "string"},
        "collision": {"type": "string"},
    }
    return {
        "type": "object",
        "properties": {
            "observations": {"type": "object", "properties": obs, "required": list(obs)},
            "type_id": {"type": "integer", "enum": cands},
            "top3": {"type": "array", "items": {"type": "integer", "enum": cands},
                     "minItems": 3, "maxItems": 3},
            "confidence": {"type": "string", "enum": ["상", "중", "하"]},
        },
        "required": ["observations", "type_id", "top3", "confidence"],
    }


def predict(row: dict, types: dict, model: str, n_frames: int, start: float, end: float,
            max_side: int, think) -> dict:
    t0 = time.perf_counter()
    frames = extract(AI_DIR / row["video_path"], n=n_frames, start=start, end=end, max_side=max_side)
    cands = sorted(place_candidates(row["place_folder"]))
    t1 = time.perf_counter()

    resp = _client.chat(
        model=model,
        messages=[{
            "role": "user",
            "content": build_prompt(row, cands, types, n_frames),
            "images": [str(p) for p in frames],
        }],
        format=build_schema(cands),
        think=think,
        options={"temperature": 0, "num_ctx": 32768},
    )
    t2 = time.perf_counter()

    out = json.loads(resp["message"]["content"])
    ranked = list(dict.fromkeys([out["type_id"], *out["top3"]]))[:3]   # type_id 를 1위로, 중복 제거

    return {
        "video_name": row["video_name"],
        "rate_a": types[ranked[0]]["rate_a"],
        "types": ranked,
        "observations": out["observations"],
        "confidence": out["confidence"],
        "n_candidates": len(cands),
        "thinking": resp["message"].get("thinking"),
        "tokens": {"prompt": resp.get("prompt_eval_count"), "output": resp.get("eval_count")},
        "seconds": {"frames": round(t1 - t0, 2), "vlm": round(t2 - t1, 2)},
    }