#!/usr/bin/env python3
"""
放在 marketing-os-radar/scripts/export_daily_feed.py
每次 GitHub Actions 跑完 TrendRadar 后自动执行：
从 output/rss/YYYY-MM-DD.db 提取最新光储竞品动态、Solplanet LinkedIn 与国内外营销案例，
导出为根目录 daily_feed.json（供 Marketing OS 网页与手机端自动拉取，全部带可点击原文链接）。
"""

import datetime
import glob
import json
import os
import sqlite3

BRAND_KEYWORDS = {
    "思格新能源": ["思格", "sigenergy"],
    "固德威": ["固德威", "goodwe"],
    "阳光电源": ["阳光电源", "sungrow"],
    "华为智能光伏": ["华为智能光伏", "华为数字能源", "fusionsolar", "华为储能", "华为光伏"],
    "麦田能源": ["麦田能源", "foxess", "fox ess"],
    "锦浪科技": ["锦浪", "solis"],
    "首航新能源": ["首航", "sofar"],
    "德业新能源": ["德业", "deye"],
    "隆基": ["隆基", "longi"],
    "禾迈": ["禾迈", "hoymiles"],
    "艾罗": ["艾罗", "solax"],
    "安泰新能源": ["安泰新能源", "antaisolar"],
    "爱旭": ["爱旭", "aiko"],
    "海辰储能": ["海辰储能", "hithium"],
    "华昱新": ["华昱欣", "华昱新", "hyxipower"],
    "晶科": ["晶科", "jinko"],
}

NOISE_WORDS = [
    "招聘", "股票代码", "涨停板", "跌停", "股市", "回购", "公告", "募集资金",
    "富途牛牛", "融资", "增持", "减持", "主力资金", "控股股东", "实控人",
    "证券之星", "东方财富", "对外投资", "专利授权", "ETF", "开盘涨", "上涨", "下跌", "财报"
]


def is_noise(title: str) -> bool:
    return any(w in title for w in NOISE_WORDS)


def main():
    today = datetime.date.today().isoformat()
    rss_dbs = sorted(glob.glob(os.path.join("output", "rss", "*.db")))
    if not rss_dbs:
        print("[WARN] No RSS sqlite db found under output/rss/")
        return

    db_path = rss_dbs[-1]
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()

    hotspots = []
    brand_cases = []
    competitor_logs = {k: [] for k in BRAND_KEYWORDS}

    tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    for t in tables:
        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t})").fetchall()]
        if "title" not in cols:
            continue
        rows = cur.execute(f"SELECT * FROM {t} ORDER BY rowid DESC LIMIT 200").fetchall()
        for row in rows:
            rec = dict(zip(cols, row))
            title = (rec.get("title") or "").strip()
            url = (rec.get("url") or rec.get("link") or "").strip()
            feed_id = str(rec.get("feed_id") or rec.get("source_id") or rec.get("feed_name") or "").lower()
            pub_date = str(rec.get("published_at") or rec.get("created_at") or today)[:10]

            if not title or is_noise(title):
                continue

            # 1. Domestic & Global Brand Marketing Cases
            if "brand-cases" in feed_id or "socialbeta" in url.lower() or "digitaling" in url.lower() or "adquan" in url.lower() or "adweek" in url.lower() or "marketingdive" in url.lower() or "campaignlive" in url.lower():
                if len(brand_cases) < 20:
                    is_global = "global" in feed_id or "adweek" in url.lower() or "marketingdive" in url.lower() or "campaignlive" in url.lower()
                    brand_cases.append({
                        "title": title,
                        "url": url,
                        "category": "整合 Campaign" if is_global else "营销观察",
                        "platform": "LinkedIn" if is_global else "全平台",
                        "sourceName": "海外顶级Campaign" if is_global else "国内营销案例(SocialBeta/数英/广告门)",
                        "date": pub_date
                    })
                continue

            # 2. Solplanet LinkedIn & Hotspots
            if "solplanet" in (title + feed_id).lower() or "aiswei" in title.lower() or "爱士惟" in title:
                hotspots.append({
                    "title": title,
                    "url": url,
                    "platform": "LinkedIn" if "linkedin" in (title + url + feed_id).lower() else "公众号",
                    "heat": "自有/海外监测",
                    "angle": "Solplanet / 爱士惟最新公开动态，点击标题直达原文",
                    "date": pub_date
                })
            elif len(hotspots) < 15:
                hotspots.append({
                    "title": title,
                    "url": url,
                    "platform": "公众号",
                    "heat": "行业动态",
                    "angle": "光储竞品最新动态，点击标题查看原文并提炼切入角度",
                    "date": pub_date
                })

            # 3. Match to 16 PV/Inverter Competitors
            t_low = title.lower()
            for brand, kws in BRAND_KEYWORDS.items():
                if any(kw in t_low for kw in kws):
                    if len(competitor_logs[brand]) < 8:
                        competitor_logs[brand].append({
                            "title": title,
                            "url": url,
                            "platform": "行业监测",
                            "date": pub_date,
                            "note": f"自动抓取自 {db_path}，点击下方链接直达原文。"
                        })

    conn.close()

    # Keep only brands that have logs
    competitor_logs = {k: v for k, v in competitor_logs.items() if v}

    payload = {
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "hotspots": hotspots[:20],
        "brandCases": brand_cases[:20],
        "competitorLogs": competitor_logs
    }

    with open("daily_feed.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"[OK] Exported daily_feed.json: {len(payload['hotspots'])} hotspots, {len(payload['brandCases'])} cases, {len(competitor_logs)} brands updated.")


if __name__ == "__main__":
    main()
