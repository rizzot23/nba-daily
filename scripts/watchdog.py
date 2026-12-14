#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""看门狗：每两小时看一眼「今天该出的几样」出没出，缺哪样补哪样。

起因（2026-12-04）：GitHub 的 schedule 当天整个丢了 —— 战报十档、英语一档
一次都没触发，只有文摘延迟 12 小时跑了一次。定时触发是「尽力而为」，靠不住，
所以加一层兜底：当天只要有任意一次 schedule 被投递（四条 workflow 任何一条），
看门狗就把缺的补上。补完照常重建站点、回写仓库。

判据都以「最近一个全部终场的比赛日」为准：
  · 战报：docs/latest.json 的 game_date 是否等于该日
  · 英语：该比赛日有没有新闻期（词库期不算，见 english_auto.done_for）
  · 文摘：samples/ESPN文摘-*.json 里有没有今天的稿子（北京 12:00 之后才要求）
  · 留洋：周三 / 周六按区间文件名判（北京 16:00 之后才要求）

用到时才会跑对应脚本，不缺就什么都不做（一次运行十几秒）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
SCRIPTS = ROOT / "scripts"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

sys.path.insert(0, str(SCRIPTS))
import english_auto as ea          # 复用它的比赛日扫描，口径必须一致


def bj_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=8)


def set_output(key: str, value: str) -> None:
    p = os.environ.get("GITHUB_OUTPUT")
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def complete_day() -> str:
    """最近一个「全部终场」的比赛日。

    不能直接用 english_auto.pick_game_date：它的门槛是「至少 2 场终场」，
    白天大多数比赛还在打的时候就会把今天认成目标日 —— 战报会缺一半场次。
    战报必须整日打完才能出，所以这里按「有比赛且全部 STATUS_FINAL」判。
    """
    from datetime import date as _date
    today = ea.bj_today()
    for back in range(0, 9):
        day = (today - timedelta(days=back)).isoformat()
        try:
            d = ea.http_json(f"{ea.ESPN}/scoreboard?dates={day.replace('-', '')}", 20)
        except Exception:
            continue
        evs = d.get("events") or []
        if not evs:
            continue
        if all(ea.is_final(e) for e in evs):
            return day
    raise RuntimeError("近 9 天没有整日打完的比赛")


def ncaa_range(today):
    """留洋该出的区间：周三出上一周，周六出本周至今。
    与 ncaa_auto.target_range 同口径 —— 那边按区间文件名判幂等，
    文件名对不上就会重复出稿，所以这里必须一字不差地跟着算。"""
    wd = today.weekday()          # 周一 = 0
    monday = today - timedelta(days=wd)
    if wd == 2:                   # 周三 → 上周一至上周日
        return monday - timedelta(days=7), monday - timedelta(days=1)
    if wd == 5:                   # 周六 → 本周一至昨天
        return monday, today - timedelta(days=1)
    return None


def morning_day() -> str | None:
    """今天早上 6 点档**该出的那一期**：北京今天-2 那个美国比赛日。

    口径来自时区，不是「target 减一天」：
      · 北京 D 06:07 ＝ 美东 D-1 17:07，当天比赛一场没开打 → 早档拿到的
        complete_day() 只能是 D-2；
      · 北京 D 15:00 以后 ＝ 美东 D 02:00，D-1 那批全终场，target 才翻到 D-1。
    所以不管几点补，早上欠下的永远是 D-2（这天没排赛再往前找）。
    12-10 就是拿 target 再减一天算的：那时 target 本来就是 12-08（早档该出的
    那期），减一天变成 12-07，于是 12-07 被重复出一期，一天挂出两期。

    12-11 起直接复用 english_auto.morning_game_date()：这条口径以前在两边
    各写了一份，改一处忘一处的风险太大。
    """
    return ea.morning_game_date()


def published_report_date() -> str:
    try:
        return str(json.loads((ROOT / "docs" / "latest.json").read_text(encoding="utf-8"))
                   .get("game_date", ""))
    except Exception:
        return ""


def has_date(pattern: str, day: str) -> bool:
    for p in SAMPLES.glob(pattern):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if str(d.get("date", ""))[:10] == day:
            return True
    return False


def run(cmd: list[str], env: dict | None = None) -> bool:
    print(f"  $ {' '.join(cmd)}")
    e = {**os.environ, **(env or {})}
    r = subprocess.run(cmd, cwd=ROOT, env=e)
    if r.returncode != 0:
        print(f"  ! 退出码 {r.returncode}")
    return r.returncode == 0


def main() -> int:
    now = bj_now()
    print(f"看门狗运行：{now:%Y-%m-%d %H:%M}（北京时间）")

    # 休赛期（12-10 用户定）：一场比赛都没有，战报不补，英语改讲联盟新闻。
    # 这时 complete_day() 会扫不到，不能像以前那样整条跳过 —— 那几天文摘和
    # 英语还得照常出，跳过就等于连文摘一起停更。
    off = False
    try:
        target = complete_day()
        print(f"  目标比赛日：{target}")
    except Exception as e:
        off = True
        target = now.date().isoformat()
        print(f"  扫不到比赛日（休赛期）：{e}")
        print(f"  → 按休赛期处理：目标日期 {target}，只补文摘与英语新闻期")

    did: list[str] = []
    # 12-06 踩过：英语稿子写出来了，但排版脚本抛 KeyError，退出码 1，
    # 整条 workflow 照样 success —— 手机上只看得到「绿」，看不到「什么都没出」。
    # 所以失败的栏目单独记下来，写进 step summary 并让最后一步标红。
    failed: list[str] = []

    # ① 战报：latest.json 是不是已经到这一天（休赛期没有比赛，不补）
    pub = published_report_date()
    print(f"  线上战报：{pub or '(读不到)'}")
    if not off and pub < target:
        print(f"  → 补战报 {target}")
        if run([sys.executable, "scripts/fetch_nba.py"],
               {"REPORT_GAME_DATE": target}):
            # 12-10 起 fetch_nba 遇到「0 场已终场」会静默退出（不出空战报），
            # 那种情况不能算补成功，否则看门狗会去重建站点、推一次空提交。
            if published_report_date() >= target:
                did.append("战报")
            else:
                print("  没有已终场的比赛，本期不出（不算失败）")
        else:
            failed.append("战报")

    # ② 英语：12-09 起主档改成「早上 6 点发前一批比赛」。
    # 补的是「今天早上 6 点档该出的那一期」，口径见 morning_day()：
    # 北京 06:00 时美东还是前一天 17:00，当天的比赛没开打，早档拿到的
    # complete_day() 是「北京今天-2」；下午 target 翻到「今天-1」时，
    # 早上那期还欠着，所以不能拿 target 再减一天（12-10 就是这么补错的）。
    # 凌晨 0–5 点不补：这个点补出来，6 点档 target 没变、已是「已出」而空转。
    # 判据用 english_auto.done_for 而不是 has_date：词库期不占用比赛日
    # （12-10 用户：「今天并没有用到任何词」），用 has_date 会把词库期
    # 当成「这一天已经出了」，补稿永远补不到。
    if off:
        # 休赛期：每天一期，素材是联盟新闻。凌晨 0–5 点不补，理由同赛季内
        # （这个点补出来，早上 6 点档就空转了）。
        if now.hour >= 6 and not ea.done_for(target):
            print(f"  → 补英语（休赛期新闻）{target}")
            if run([sys.executable, "scripts/english_auto.py",
                    "--offseason", "--date", target]):
                did.append("英语")
            else:
                failed.append("英语")
    else:
        want = morning_day()
        if now.hour >= 6 and want:
            if not ea.done_for(want):
                print(f"  → 补英语 {want}（早档该出的那期；当前 target {target}）")
                if run([sys.executable, "scripts/english_auto.py", "--date", want]):
                    did.append("英语")
                else:
                    failed.append("英语")
            elif not ea.issue_today():
                # 12-12 用户定：早档那期已出、但今天北京还没有任何一期，也要兜住
                # ——06:07 那档被 schedule 丢掉时，看门狗按「比赛日已出」直接放过，
                # 当天英语栏目就整天空着（12-12 实测）。
                # 不传 --date，走 english_auto 的自动模式：它自己按 morning_game_date
                # 判出「已出且今天无内容」→ 补一期词库占位（占位不占比赛日，第二天
                # 照常出新闻期），一天只会有一期。
                print(f"  → 早档那期（{want}）已出，但今天还没有任何一期：补一期词库占位")
                if run([sys.executable, "scripts/english_auto.py"]):
                    if ea.issue_today():
                        did.append("英语")
                    else:
                        print("  自动模式没写出新稿（今天仍无内容，但不算失败）")
                else:
                    failed.append("英语")

    # ③ 文摘：今天有没有稿子（12:00 之后才要求 —— 12-09 起主档就是北京 12:00，
    # 更早去补只会撞上「候选全是短稿 / 盘口榜单」然后标红失败）
    today = now.date().isoformat()
    if now.hour >= 12 and not has_date("ESPN文摘-*.json", today):
        # 22 点之后是当天最后一次机会（22:13 那档）：降门槛兜底——候选门槛
        # 70→36 词、只摘 1 段。12-14 白天 ESPN 只发了三篇 230–280 词短讯，
        # 两档看门狗都被 70 词门槛挡死、连续标红，宁可出短稿也别空手收工。
        # 只给「定时档」：手动触发（workflow_dispatch / issue / 本地）是用户主动
        # 要看正常质量的稿，不降门槛（12-14 用户定）。
        # 次日 00:07 那档也不参与：跨日后 bj_today() 已翻页，出了会抢第二天额度
        # （12-12 凌晨抢跑就是这病）。
        lowbar = now.hour >= 22 and os.environ.get("GITHUB_EVENT_NAME") == "schedule"
        print(f"  → 补文摘 {today}" + ("（收尾档：降门槛、短稿）" if lowbar else ""))
        cmd = [sys.executable, "scripts/espn_digest.py"] + (["--lowbar"] if lowbar else [])
        if run(cmd):
            did.append("文摘")
        else:
            failed.append("文摘")

    # ④ 留洋：只在周三 / 周六出（12-05 加。12-05 那天周六 14:00 这一档
    # 整档没投递，之前看门狗只盯战报/英语/文摘，留洋没人兜，白丢一周）
    rng = ncaa_range(now.date())
    if rng:
        start, end = rng
        arch = SAMPLES / "archive" / f"中国球员留洋-{start.isoformat()}_{end.isoformat()}.md"
        gate = 16   # 周三、周六统一北京 16:00 出稿（12-10 用户定，原 18/14 分两档）
        if now.hour >= gate and not arch.exists():
            print(f"  → 补留洋 {start} — {end}")
            ok = run([sys.executable, "scripts/ncaa_auto.py"])
            # 休赛期 ncaa_auto 会因「区间内没有比赛」静默退出，不留归档文件。
            # 这时既不算补成功（否则白白重建站点 + 空提交），也不算失败。
            if arch.exists():
                did.append("留洋")
            elif ok:
                print("  区间内没有比赛（休赛期），本期不出")
            else:
                failed.append("留洋")

    if failed:
        msg = "、".join(failed)
        print(f"  !! 补稿失败：{msg}（原因见上面的报错）")
        set_output("failed", msg)
        sp = os.environ.get("GITHUB_STEP_SUMMARY")
        if sp:
            with open(sp, "a", encoding="utf-8") as f:
                f.write("### 看门狗补稿失败\n\n")
                f.write(f"- 失败：{msg}\n")
                f.write(f"- 补成功：{'、'.join(did) or '无'}\n")
                f.write("\n补成功的部分照常提交；失败的栏目下一档会重试。\n")

    if not did:
        print("  该出的都在，什么都不用做" if not failed else "  只补失败，没有可提交的内容")
        set_output("changed", "false")
        return 0

    print(f"  补出：{'、'.join(did)}")
    print("  → 重建站点")
    run([sys.executable, "scripts/site_build.py", "--offline", "--out", "docs"])
    set_output("changed", "true")
    set_output("summary", "、".join(did))
    return 0


if __name__ == "__main__":
    sys.exit(main())
