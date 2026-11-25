"""根据东八区标准时间排盘。"""

import argparse
import json
from datetime import date, time

from lunar_python import Lunar, Solar


def birth_chart(year, month, day, hour, minute, gender, calendar, leap=False):
    time(hour, minute)
    if gender not in ("男", "女"):
        raise ValueError("请选择男或女以计算大运")
    if calendar == "公历":
        if leap:
            raise ValueError("只有农历可以指定闰月")
        date(year, month, day)
        lunar = Solar.fromYmdHms(year, month, day, hour, minute, 0).getLunar()
    elif calendar == "农历" and 1 <= month <= 12:
        lunar = Lunar.fromYmdHms(year, -month if leap else month, day, hour, minute, 0)
    else:
        raise ValueError("请检查历法和月份")

    pillars = lunar.getEightChar()
    pillars.setSect(2)  # 晚子时的日柱按当天计算
    yun = pillars.getYun(int(gender == "男"), 1)
    return {
        "公历出生时间": lunar.getSolar().toYmdHms(),
        "四柱": dict(年柱=pillars.getYear(), 月柱=pillars.getMonth(),
                   日柱=pillars.getDay(), 时柱=pillars.getTime()),
        "起运日期": yun.getStartSolar().toYmd(),
        "大运": [
            dict(干支=period.getGanZhi(), 起始年份=period.getStartYear(), 结束年份=period.getEndYear())
            for period in yun.getDaYun() if period.getIndex() > 0
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("calendar", choices=["公历", "农历"])
    for field in ("year", "month", "day", "hour", "minute"):
        parser.add_argument(field, type=int)
    parser.add_argument("gender", choices=["男", "女"])
    parser.add_argument("--leap", action="store_true", help="农历闰月")
    try:
        chart = birth_chart(**vars(parser.parse_args()))
    except Exception as error:
        parser.exit(2, f"排盘失败：{error}\n")
    print(json.dumps(chart, ensure_ascii=False, indent=2))
