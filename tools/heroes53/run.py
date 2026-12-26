"""53차 경로 실행: 52차 경로 A 원본에 강화 설계안을 얹어 같은 재고·시작일·하루 접속·시드·표본으로 돌린다.

    PYTHONPATH=. python tools/heroes53/run.py --data webdata [--samples 1000] [--workers 4]

- 실행 1 「비교안」: 화면을 처음 열었을 때의 다섯 안(기본 · 일반 상시 · 상위 상시 · 마지막만 상위 · 일반→상위 혼합, 상위가 없으면 일반).
- 실행 2 「추가·대체」: 마지막 단계만 일반. 한쪽은 기본 비용에 더하고 다른 쪽은 뉴에라의 강화석 10개를 뺀다(대체는 설계 가정).
- 실행 3 「부족할 때」: 상위 상시에서 재료가 없을 때 하위 재료를 쓰는 안과 구할 때까지 기다리는 안.
상위 재료의 +6%p는 이용자 글의 값이고 제작식은 공식이다. 저장된 표본이 있으면 다시 쓴다.
"""
import argparse
import copy
import json
import time
from pathlib import Path

SRC = "ex-heroes_kr_route_a_52"


def designs(base):
    d = base["design"]
    stone = next(k for k, v in base["names"].items() if v == "뉴에라의 강화석")
    last = str(d["to"])
    swap = copy.deepcopy(d)
    swap["name"] = "마지막 단계 일반: 추가와 대체"
    b = swap["aids"].pop("high") and swap["aids"]["basic"]
    swap["aids"]["swap"] = dict(copy.deepcopy(b), name="일반(대체 가정)", mode="swap", swap={"item": stone, "qty": d["steps"][-1]["cost"][stone]}, level="설계 가정", assume="뉴에라의 강화석 전량을 대신한다고 둔 설계 가정")
    swap["plans"] = [{"id": "add", "name": "마지막만 일반(추가)", "use": {last: [{"aid": "basic", "from": 0}]}, "short": "base"},
                     {"id": "swap", "name": "마지막만 일반(대체 가정)", "use": {last: [{"aid": "swap", "from": 0}]}, "short": "base"}]
    swap.update(base="add", pick="swap")
    short = copy.deepcopy(d)
    short["name"] = "상위가 모자랄 때의 행동"
    every = next(p for p in d["plans"] if p["id"] == "high")["use"]
    short["plans"] = [{"id": "high_low", "name": "상위 상시(없으면 일반)", "use": every, "short": "lower"}, {"id": "high_wait", "name": "상위 상시(구할 때까지 대기)", "use": every, "short": "wait"}]
    short.update(base="high_low", pick="high_wait")
    return {"plans": d, "swap": swap, "short": short}



def main():
    from growthsim.web.app import App
    from tools.heroes53.paths import Paths
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="webdata")
    ap.add_argument("--samples", type=int, default=1000)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    app = App(a.data, workers=a.workers)
    paths = Paths(app)
    base, ids = paths.base(SRC), {}
    for k, d in designs(base).items():
        r = paths.apply({"design": d, "samples": a.samples, "request_key": f"h53-{k}-{a.samples}"})
        ids[k] = r["run"]
        t = time.time()
        while (j := app.tempo.job(r["run"]))["state"] in ("queued", "running"):
            time.sleep(1)
            if time.time() - t > 60:
                t = time.time()
                print(k, f"{j['done']}/{j['total']}", j["phase"], flush=True)
        print(k, r["run"], j["state"], j["seconds"], j["error"] or "", flush=True)
        if j["state"] != "done":
            raise SystemExit(1)
    (Path(a.data) / "enhance" / "h53.json").write_text(json.dumps(ids), encoding="utf-8")


if __name__ == "__main__":
    main()
