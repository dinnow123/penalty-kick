#!/usr/bin/env python3
"""'읽힘' 판정의 기준 분포를 크게 만들어 저장한다.

버릇 없이 반반으로 찬 난수 수열 20만 개(150판)마다 세 주 지표(N1 적중 수, N3 적중 수, LZ 조각 수)를 구해서,
판정에 필요한 만큼만 줄인 표로 analysis/pk/read_null_150.json에 둔다. 분석(pk/metrics.py의 family_test)은
이 표를 읽어서 '세 지표 가운데 가장 강한 것'이 우연히 어디까지 나오는지와 견준다.

기준 분포를 2,000개쯤으로만 만들면 5% 경계가 표본마다 조금씩 달라져서 우연 비율이 5%를 넘을 수 있다.
그래서 크게 만들어 저장해 둔다. 지표 계산(예측기, LZ)을 바꿨을 때만 다시 만든다(tests가 알려 준다).

사용법
    python analysis/make_read_null.py            # 150판, 20만 개. 코어 4개로 약 1분
    python analysis/make_read_null.py --n 150 --chunks 20
"""

import argparse
import json
import multiprocessing
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pk.metrics import NULL_FILE, NULL_SEED, null_cells, null_triples    # noqa: E402

CHUNK = 10000          # 한 묶음의 수열 수
CHECK = 200            # 저장해 두는 대조용 수열 수(첫 묶음의 앞부분. 지표 계산이 바뀌었는지 테스트가 이것으로 확인한다)


def one_chunk(args):
    n, chunk = args
    return null_triples(n, CHUNK, NULL_SEED, chunk)


def main(argv=None):
    ap = argparse.ArgumentParser(description="'읽힘' 판정의 기준 분포 만들기")
    ap.add_argument("--n", type=int, default=150, help="한 쿼터의 판수")
    ap.add_argument("--chunks", type=int, default=20, help="묶음 수(묶음마다 수열 %d개)" % CHUNK)
    args = ap.parse_args(argv)
    with multiprocessing.Pool() as pool:
        parts = pool.map(one_chunk, [(args.n, chunk) for chunk in range(args.chunks)])
    cells = {}
    for part in parts:
        for key, count in null_cells(part).items():
            cells[key] = cells.get(key, 0) + count
    data = {
        "about": "버릇 없는 난수 수열에서 세 주 지표가 어떻게 나오는지의 기준 분포. analysis/make_read_null.py로 생성.",
        "n": args.n, "seed": NULL_SEED, "chunk_size": CHUNK, "chunks": args.chunks, "n_seq": CHUNK * args.chunks,
        "cells_about": "[N1·N3 중 큰 적중 수, LZ 조각 수, 그런 수열의 수]",
        "cells": [[m, c, count] for (m, c), count in sorted(cells.items())],
        "check": [list(t) for t in parts[0][:CHECK]],
    }
    path = NULL_FILE % args.n
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print("저장: %s (수열 %s개, 칸 %d개, %d KB)" % (path, "{:,}".format(data["n_seq"]), len(data["cells"]),
                                               max(1, os.path.getsize(path) // 1024)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
