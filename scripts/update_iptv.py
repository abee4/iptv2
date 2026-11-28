#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
广州移动 · 4K 优先直播源 每日自动更新脚本

流程：
 1. 抓取上游公开源（GitHub / jsDelivr）
 2. 解析 m3u / txt 两种格式，按频道名归类
 3. 公网源逐条测活（200 且内容以 #EXTM3U 开头）；移动专网源不测（测了必挂）
 4. 维护 state.json：公网源连续 3 天失败 → 删除；移动源 3 天不在上游出现 → 删除
 5. 同一频道保留最多 3 条有效源做备用
 6. 输出 gzyd_4k.txt（OK影视 / 影视仓等可直接订阅）

用法：python scripts/update_iptv.py
"""

import json
import os
import re
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

import requests

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_TXT = os.path.join(BASE, "gzyd_4k.txt")
STATE = os.path.join(BASE, "state.json")
UA = {"User-Agent": "AptvPlayer/1.3.4"}

# ---------------- 上游源 ----------------
SOURCES = [
    ("suxuang",  "https://raw.githubusercontent.com/suxuang/myIPTV/main/ipv4.m3u"),
    ("vbskycn",  "https://raw.githubusercontent.com/vbskycn/iptv/master/tv/iptv4.txt"),
    ("hujingguang", "https://raw.githubusercontent.com/hujingguang/ChinaIPTV/main/cnTV1_ALL.m3u8"),
    ("gd_mobile", "https://raw.githubusercontent.com/imDazui/Tvlist-awesome-m3u-m3u8/master/m3u/"
                  + urllib.parse.quote("广东移动组播.m3u")),
    ("south_all", "https://gcore.jsdelivr.net/gh/SiberiaApp/lue.github.io/tvhubnew.txt"),
    ("us",       "https://iptv-org.github.io/iptv/countries/us.m3u"),
    ("hk",       "https://iptv-org.github.io/iptv/countries/hk.m3u"),
    ("mo",       "https://iptv-org.github.io/iptv/countries/mo.m3u"),
    ("tw",       "https://iptv-org.github.io/iptv/countries/tw.m3u"),
]

# 移动专网地址特征（这类地址只在移动宽带内可播，云端测活一定失败，不能按测活结果判死）
MOBILE_PREFIX = ("39.134.", "39.135.", "111.20.", "111.22.", "111.24.", "183.238.",
                 "120.196.", "120.232.", "221.179.", "117.148.", "113.106.", "116.199.")
MOBILE_HOSTKW = ("chinamobile", "miguvideo", "migu.", "dbiptv")

US_BRANDS = [
    "CNN", "CBS News", "NBC News", "ABC News", "Newsmax", "Fox News", "Fox Weather",
    "MSNBC", "Bloomberg", "CNBC", "The Weather Channel", "AccuWeather", "MLB", "NHL",
    "NBA", "NFL", "ESPN", "Tennis Channel", "beIN SPORTS", "Bravo", "Comedy Central",
    "Paramount", "Hallmark", "ION", "Charge!", "MeTV", "Crunchyroll", "MTV", "VH1",
    "TV Land", "PBS", "Smithsonian", "Discovery", "History", "Pluto TV", "BET",
    "Autentic", "Bounce", "True History", "SPEEDVISION", "PursuitUP", "NBCLX",
]
GD_LOCAL = ["广州", "南国都市", "珠江", "广东体育", "广东影视", "广东新闻",
            "广东综艺", "广东公共", "广视", "粤语", "广东珠江"]
HMT = ["香港", "澳门", "台湾", "翡翠", "明珠", "无线", "TVB", "澳视", "莲花", "中天",
       "东森", "三立", "民视", "台视", "中视", "华视", "公视", "凤凰", "ViuTV", "HOY"]
CCTV = re.compile(r"^(CCTV|CGTN|CETV|中央|央视)", re.I)


# ---------------- 抓取与解析 ----------------
def fetch(url, timeout=25):
    try:
        r = requests.get(url, headers=UA, timeout=timeout)
        if r.status_code == 200 and len(r.text) > 50:
            return r.text
        print(f"  [warn] {r.status_code} {url}", file=sys.stderr)
    except Exception as e:
        print(f"  [warn] {type(e).__name__} {url}", file=sys.stderr)
    return ""


def parse(text):
    """兼容 m3u 与 '频道名,地址' 的 txt"""
    items, cur, group = [], None, ""
    if "#EXTM3U" in text:
        for line in text.splitlines():
            if line.startswith("#EXTINF"):
                m = re.search('group-title="([^"]*)"', line)
                group = m.group(1) if m else ""
                cur = line.split(",")[-1].strip()
            elif line.startswith(("http://", "https://", "rtp://", "rtsp://")) and cur:
                items.append((clean(cur), line.strip(), group))
                cur = None
    else:
        for line in text.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.endswith("#genre#") or ",#genre#" in s:
                group = s.split(",#genre#")[0]
                continue
            if "," in s and "http" in s:
                name, _, url = s.rpartition(",")
                if "$" in url:          # 有些列表用 url$标签 标记区域
                    url = url.split("$", 1)[0]
                if url.startswith("http"):
                    items.append((clean(name), url.strip(), group))
    return items


def clean(name):
    name = name.replace("\ufeff", "").strip()
    name = re.sub(r"\[[^\]]*\]|\([^)]*\)|（[^）]*）", "", name)
    name = re.sub(r"\s+", " ", name).strip(" -_")
    return name or "未命名"


# ---------------- 归类 ----------------
MOBILE_IPS = set()          # 由 ip-api 判定出来的中国移动 IP


def classify_hosts(items):
    """用 ip-api 批量判定 IP 归属，避免把移动专网源当公网源误删"""
    hosts = sorted({urllib.parse.urlparse(i["url"]).hostname for i in items
                    if re.match(r"^\d+\.\d+\.\d+\.\d+$",
                                urllib.parse.urlparse(i["url"]).hostname or "")})
    for i in range(0, len(hosts), 100):
        try:
            r = requests.post("http://ip-api.com/batch?fields=query,as",
                              json=hosts[i:i + 100], timeout=20).json()
            for x in r:
                if "China Mobile" in (x.get("as") or ""):
                    MOBILE_IPS.add(x.get("query"))
        except Exception as e:
            print(f"  [warn] ASN 判定失败：{e}", file=sys.stderr)


def is_mobile(url):
    host = urllib.parse.urlparse(url).hostname or ""
    if host in MOBILE_IPS:
        return True
    if host.startswith(MOBILE_PREFIX) or any(k in host for k in MOBILE_HOSTKW):
        return True
    return "/udp/" in url or "/rtp/" in url


K4_BLACK = ("电影", "剧场", "轮播", "春晚", "孙悟空", "Clarity", "点播", "预告",
            "放羊", "电视剧", "动画", "综艺秀")


def is_4k(name, url):
    if not re.search(r"4k|8k|uhd|超高清", name, re.I):
        return False
    if any(b.lower() in name.lower() for b in K4_BLACK):
        return False
    return bool(re.search(r"(卫视|CCTV|咪咕|爱上|华数|纯享|欢笑|五大联赛|南国都市|苏州|"
                          r"河北|综艺|纪实|纪录|体育|超高清|4K|台|频道)", name, re.I))


def category(name, url):
    if is_4k(name, url):
        return "4K"
    if CCTV.search(name):
        return "央视"
    if any(k in name for k in GD_LOCAL):
        return "广州本地"
    if any(k in name for k in HMT):
        return "港澳台"
    if "卫视" in name:
        return "省台"
    if any(re.search(r"(?<![A-Za-z])" + re.escape(k) + r"(?![A-Za-z])", name, re.I)
           for k in US_BRANDS):
        return "美国"
    return "其他"


def score(name, cat):
    if cat == "4K":
        return 100
    if cat == "央视":
        return 95
    if cat == "省台":
        return 85
    if cat == "广州本地":
        return 80
    if cat == "港澳台":
        return 70
    if cat == "美国":
        return 60
    return 0


# ---------------- 测活 ----------------
def alive(url):
    """测活：2 次机会，避免偶发超时把好源判死；200 且内容是 m3u 才算有效"""
    for attempt in range(2):
        try:
            r = requests.get(url, headers=UA, timeout=(6, 8), stream=True, verify=False)
            ct = r.headers.get("content-type", "").lower()
            body = b""
            if "mpegurl" in ct or "text" in ct:
                body = b"".join(r.iter_content(1024))[:1024]
            ok = r.status_code == 200 and ("mpegurl" in ct or body.strip().startswith(b"#EXTM3U"))
            r.close()
            if ok or attempt == 1:
                return ok
        except Exception:
            pass
        time.sleep(0.3)
    return False


def main():
    today = time.strftime("%Y-%m-%d")
    st = {"items": {}}
    if os.path.exists(STATE):
        try:
            st = json.load(open(STATE, encoding="utf-8"))
        except Exception:
            pass
    old = st.get("items", {})

    # 1) 抓取
    cand = []
    for key, url in SOURCES:
        print(f"fetch {key} ...", file=sys.stderr)
        txt = fetch(url)
        if not txt:
            continue
        for name, u, g in parse(txt):
            cand.append({"src": key, "name": name, "url": u,
                         "cat": category(name, u), "seen_up": today})

    # 2) 去重（同名 + 同地址只留一条）
    uniq, seen = [], set()
    for c in cand:
        k = (c["name"], c["url"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(c)

    # 3) 打分排序，挑出要测活的（公网 + 有价值分类）
    classify_hosts(uniq)
    for c in uniq:
        c["mobile"] = is_mobile(c["url"])
        c["prio"] = score(c["name"], c["cat"])
    uniq.sort(key=lambda x: (-x["prio"], x["name"]))

    to_test = [c for c in uniq if not c["mobile"] and c["prio"] > 0][:600]
    print(f"候选 {len(uniq)}，待测活 {len(to_test)}", file=sys.stderr)
    with ThreadPoolExecutor(max_workers=24) as ex:
        oks = list(ex.map(lambda c: alive(c["url"]), to_test))
    for c, ok in zip(to_test, oks):
        c["ok"] = ok

    # 4) 状态维护
    cur_urls = {c["url"] for c in uniq}
    keep, new_state = [], {}
    for c in uniq:
        rec = old.get(c["url"], {})
        if c["mobile"]:
            r = {"name": c["name"], "mobile": True, "streak": 0, "missed": 0,
                 "last_seen": today, "last_ok": rec.get("last_ok")}
        else:
            ok = c.get("ok")
            streak = (0 if ok else rec.get("streak", 0) + 1) if ok is not None else rec.get("streak", 0)
            if streak >= 3:
                continue                      # 连续 3 天失效 → 淘汰
            r = {"name": c["name"], "mobile": False, "streak": streak, "missed": 0,
                 "last_seen": today,
                 "last_ok": today if ok else rec.get("last_ok")}
        keep.append((c, r))
        new_state[c["url"]] = r

    # 上游本次没出现的老条目：给 3 天宽限期，不立刻删
    for url, rec in old.items():
        if url in cur_urls:
            continue
        missed = rec.get("missed", 0) + 1
        if missed >= 3:
            continue
        rec = dict(rec, missed=missed, last_seen=today)
        name = rec.get("name", "未命名")
        fake = {"src": "grace", "name": name, "url": url,
                "cat": category(name, url), "mobile": rec.get("mobile", False),
                "prio": score(name, category(name, url)), "ok": True}
        keep.append((fake, rec))
        new_state[url] = rec

    # 5) 每个频道最多 3 条，优先留刚测活的、公网的
    order = {"4K": 0, "央视": 1, "省台": 2, "广州本地": 3, "港澳台": 4, "美国": 5, "其他": 9}
    keep.sort(key=lambda x: (order.get(x[0]["cat"], 9), x[0]["name"], not x[0].get("ok"), x[0]["mobile"]))
    CAP = {"4K": 70, "央视": 70, "省台": 50, "广州本地": 30, "港澳台": 60, "美国": 95}
    cnt, final, seen_url = {}, [], set()
    for c, rec in keep:
        if c["cat"] == "其他":
            continue
        if c["url"] in seen_url:
            continue
        n = cnt.get(c["name"], 0)
        g = sum(1 for f in final if f["cat"] == c["cat"])
        if n >= 3 or g >= CAP.get(c["cat"], 50):
            continue
        cnt[c["name"]] = n + 1
        seen_url.add(c["url"])
        final.append(c)

    # 6) 渲染 txt
    groups = [("4K-公网直连", "4K", False), ("4K-移动专网", "4K", True),
              ("央视", "央视", None), ("省台卫视", "省台", None),
              ("广州本地", "广州本地", None), ("港澳台", "港澳台", None),
              ("美国", "美国", None)]
    lines = []
    for title, cat, mob in groups:
        rows = [c for c in final if c["cat"] == cat and (mob is None or c["mobile"] == mob)]
        if not rows:
            continue
        lines.append(f"{title},#genre#")
        for c in rows:
            tag = "" if cat == "4K" else ("·移动" if c["mobile"] else "")
            lines.append(f"{c['name']}{tag},{c['url']}")
    open(OUT_TXT, "w", encoding="utf-8").write("\n".join(lines) + "\n")

    keep_urls = {c["url"] for c in final}
    new_state = {u: r for u, r in new_state.items() if u in keep_urls or r.get("streak", 0) > 0}
    st = {"updated": time.strftime("%Y-%m-%d %H:%M"), "items": new_state}
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    print(f"输出 {len(lines)} 行 / 频道 {len(final)} 条 → {OUT_TXT}", file=sys.stderr)
    by = {}
    for c in final:
        by[c["cat"]] = by.get(c["cat"], 0) + 1
    print("分类统计:", by, file=sys.stderr)


if __name__ == "__main__":
    main()
