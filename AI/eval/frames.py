"""
영상 -> 비전 모델 입력 프레임

- 추출한 프레임은 data/frames/ 에 캐시 (git 제외: 원본 프레임은 AI Hub 정책상 공개 금지)
- 영상은 충돌 시점 앞뒤 5초로 잘려 있음 (10초, 15fps) -> 충돌은 약 5초 지점
- 각 프레임 왼쪽 위에 순서/시각 표시 (모델이 시간 순서를 알 수 있게)

실행 (AI 폴더에서): python -m eval.frame     # 충돌 시점 눈으로 확인용 시트 생성
"""
from pathlib import Path

import cv2
import numpy as np

from eval.labels import AI_DIR

FRAMES_DIR = AI_DIR / "data" / "frames"


def frame_times(n: int, start: float, end: float) -> list[float]:
    """start~end 초 구간을 n 장으로 균등 분할 (양 끝 포함)"""
    if n == 1:
        return [(start + end) / 2]
    
    return [round(start + (end - start) * i / (n - 1), 2) for i in range(n)]


def extract(video_path, 
            n: int = 8, 
            start: float = 2.0, 
            end: float = 7.0,
            max_side: int = 1024, 
            label: bool = True) -> list[Path]:
    """영상에서 n 장 추출 -> jpg 경로 목록 (이미 있으면 캐시 사용)"""
    video_path = Path(video_path)
    key = f"{video_path.stem}_n{n}_s{start}_e{end}_m{max_side}_l{int(label)}"
    out_dir = FRAMES_DIR / key
    paths = [out_dir / f"{i:02d}.jpg" for i in range(n)]

    if all(p.exists() for p in paths):
        return paths

    cap = cv2.VideoCapture(str(video_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 15.0
    times = frame_times(n, start, end)
    wanted = {min(round(t * fps), 149): i for i, t in enumerate(times)}

    # 탐색(seek) 대신 순차 읽기: mp4 에서 프레임 위치가 정확하고, 150 프레임이라 충분히 빠름
    frames, idx = {}, 0
    while len(frames) < len(wanted):
        ok, frame = cap.read()
        if not ok:
            break
        if idx in wanted:
            frames[wanted[idx]] = frame
        idx += 1
    cap.release()
    if len(frames) < len(wanted):
        raise ValueError(f"프레임 부족: {video_path.name} ({len(frames)}/{len(wanted)})")

    out_dir.mkdir(parents=True, exist_ok=True)
    for i, p in enumerate(paths):
        img = frames[i]
        h, w = img.shape[:2]
        scale = max_side / max(h, w)
        if scale < 1:
            img = cv2.resize(img, (round(w * scale), round(h * scale)), interpolation=cv2.INTER_AREA)
        if label:
            text = f"{i + 1}/{n}  t={times[i]:.1f}s"
            cv2.putText(img, text, (12, 36), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 5, cv2.LINE_AA)
            cv2.putText(img, text, (12, 36), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return paths


def contact_sheet(paths: list[Path], out: Path, cols: int = 4) -> Path:
    """프레임들을 격자 한 장으로 (눈으로 확인용 / 나중에 '격자 입력' 절제 실험용)"""
    imgs = [cv2.imread(str(p)) for p in paths]
    h, w = imgs[0].shape[:2]
    rows = -(-len(imgs) // cols)
    sheet = np.zeros((rows * h, cols * w, 3), dtype=np.uint8)
    for k, img in enumerate(imgs):
        r, c = divmod(k, cols)
        sheet[r * h:(r + 1) * h, c * w:(c + 1) * w] = img
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), sheet, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return out


def main():
    """장소별로 dev 영상 2개씩: 0.5~9.5초를 1초 간격(10장)으로 뽑아 시트로 -> 충돌 시점 확인"""
    from eval.dataset import load_labels, load_split

    labels = {r["video_name"]: r for r in load_labels()}
    picked, per_place = [], {}
    for name in load_split("dev"):
        place = labels[name]["place_folder"]
        if per_place.get(place, 0) < 2:
            per_place[place] = per_place.get(place, 0) + 1
            picked.append(name)

    for name in picked:
        row = labels[name]
        paths = extract(AI_DIR / row["video_path"], n=10, start=0.5, end=9.5, max_side=640)
        out = contact_sheet(paths, FRAMES_DIR / "_check" / f"{name}.jpg", cols=5)
        print(f"{row['place_folder']:24s} 시점 {row['point_of_view']}  유형 {row['accident_type']:>3s}  -> {out}")


if __name__ == "__main__":
    main()