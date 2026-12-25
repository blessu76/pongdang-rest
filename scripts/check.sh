#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

python3 scripts/kit_lock.py check
python3 -m unittest discover -s tests
python3 scripts/build_site.py
python3 scripts/build_site.py --check
# 검색 노출(GEO) 검사 — 킷 v0.10.0 의 geocheck. 문제가 있으면 여기서 멈춘다.
# geo.json 이 있으면 그것으로(robots·언어 목록까지 검사), 없으면 --host 로 호스트만.
if [ -f geo.json ]; then
  PYTHONPATH=vendor python3 -m ipe_web_kit.geocheck public --config geo.json
else
  PYTHONPATH=vendor python3 -m ipe_web_kit.geocheck public --host pongdang.ipe.rest
fi
echo GREEN
