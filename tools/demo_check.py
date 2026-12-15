#!/usr/bin/env python3
"""演示模式一致性检查：列表与详情数值必须对得上。

用法（需先启动服务）:
  python tools/demo_check.py
"""

import json
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config  # noqa: E402

BASE = "http://127.0.0.1:{}".format(config.app.port)


def get(path: str):
    with urlopen(BASE + path, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def main() -> int:
    charges = get("/api/charges?days=90&limit=3&demo=1")
    for row in charges["items"]:
        detail = get("/api/charges/{}?demo=1".format(row["id"]))
        curve = detail["curve"]
        energy = curve[-1]["charge_energy_added"] if curve else 0
        process = detail["process"]
        print(
            "charge {} | list: {} kWh {}->{}% {} | detail: {} kWh "
            "{}->{}% curveSum={}".format(
                row["id"],
                row["energyAdded"],
                row["startBattery"],
                row["endBattery"],
                row["startDate"],
                process["charge_energy_added"],
                process["start_battery_level"],
                process["end_battery_level"],
                energy,
            )
        )

    drives = get("/api/drives?days=90&limit=2&demo=1")
    for drive in drives["items"]:
        detail = get("/api/drives/{}?demo=1".format(drive["id"]))
        info = detail["drive"]
        print(
            "drive {} | list: {}km {}min | detail: {}km {}min {}km/h energy={}".format(
                drive["id"],
                drive["distance"],
                drive["durationMin"],
                info["distance"],
                info["duration_min"],
                info["speed_max"],
                detail["energyKwh"],
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
