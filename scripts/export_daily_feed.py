#!/usr/bin/env python3
"""
放在 marketing-os-radar/scripts/export_daily_feed.py (v5.1)
每次 GitHub Actions 跑完 TrendRadar 后自动执行：
1. 从 output/rss/YYYY-MM-DD.db 提取最新光储竞品动态、Solplanet LinkedIn 与国内外营销案例（均带可点击原文链接）；
2. 若环境变量中存在免费 AI_API_KEY，自动调用 Gemini 3.5 Flash-Lite 对前 8 条营销案例预先生成 5 维品牌总监深度拆解，
   让手机/电脑打开 Marketing OS 时直接看到完整实质分析而非空壳占位字！
"""

import datetime
import glob
import json
import os
import sqlite3
import urllib.request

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


def enrich_cases_with_gemini(cases):
    api_key = os.environ.get("AI_API_KEY", "").strip()
    if not api_key or not cases:
        return cases
    model = os.environ.get("AI_MODEL", "gemini-3.5-flash-lite").replace("gemini/", "").strip() or "gemini-3.5-flash-lite"
    batch = cases[:8]
    titles_str = "\n".join([f"{i+1}. {c['title']} ({c.get('sourceName','')})" for i, c in enumerate(batch)])
    prompt = (
        "你是15年经验的品牌营销总监。请针对以下每条品牌营销案例标题，输出一个纯 JSON 数组（不要 markdown 围栏），"
        "数组长度与输入一致，每项包含5个简洁有力的中文字段："
        "goal(商业目标/背景，30字内), distilled(核心创意与打法拆解，50字内), excerpt(表达/执行看点，40字内), "
        "logic(底层营销逻辑/心智模型，40字内), template(可迁移到品牌/B2B营销的启发，45字内)。\n\n"
        f"{titles_str}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=35) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]).strip()
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(text)
        if isinstance(parsed, list):
            for idx, item in enumerate(parsed[:len(batch)]):
                if isinstance(item, dict):
                    for k in ("goal", "distilled", "excerpt", "logic", "template"):
                        if item.get(k):
                            batch[idx][k] = str(item[k])
            print(f"[OK] AI pre-enriched {min(len(parsed), len(batch))} brand cases.")
    except Exception as exc:
        print(f"[WARN] AI pre-enrich skipped: {exc}")
    return cases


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
        rows = cur.execute(f"SELECT * FROM {t} ORDER BY rowid DESC LIMIT 250").fetchall()
        for row in rows:
            rec = dict(zip(cols, row))
            title = (rec.get("title") or "").strip()
            url = (rec.get("url") or rec.get("link") or "").strip()
            summary = (rec.get("summary") or rec.get("description") or "").strip()
            feed_id = str(rec.get("feed_id") or rec.get("source_id") or rec.get("feed_name") or "").lower()
            pub_date = str(rec.get("published_at") or rec.get("created_at") or today)[:10]

            if not title or is_noise(title):
                continue

            if "brand-cases" in feed_id or any(d in url.lower() for d in ("socialbeta", "digitaling", "adquan", "adweek", "marketingdive", "campaignlive")):
                if len(brand_cases) < 20:
                    is_global = "global" in feed_id or any(d in url.lower() for d in ("adweek", "marketingdive", "campaignlive"))
                    brand_cases.append({
                        "title": title,
                        "url": url,
                        "summary": summary[:160] if summary else "",
                        "category": "整合 Campaign" if is_global else "营销观察",
                        "platform": "LinkedIn" if is_global else "全平台",
                        "sourceName": "海外顶级Campaign" if is_global else "国内营销案例(SocialBeta/数英/广告门)",
                        "date": pub_date
                    })
                continue

            if "solplanet" in (title + feed_id).lower() or "aiswei" in title.lower() or "爱士惟" in title:
                hotspots.append({
                    "title": title,
                    "url": url,
                    "platform": "LinkedIn" if "linkedin" in (title + url + feed_id).lower() else "公众号",
                    "heat": "自有/海外监测",
                    "angle": summary[:100] if summary else "Solplanet / 爱士惟最新公开动态，点击标题直达原文",
                    "date": pub_date
                })
            elif len(hotspots) < 15:
                hotspots.append({
                    "title": title,
                    "url": url,
                    "platform": "公众号",
                    "heat": "行业动态",
                    "angle": summary[:100] if summary else "光储竞品最新动态，点击标题查看原文",
                    "date": pub_date
                })

            t_low = title.lower()
            for brand, kws in BRAND_KEYWORDS.items():
                if any(kw in t_low for kw in kws):
                    if len(competitor_logs[brand]) < 8:
                        competitor_logs[brand].append({
                            "title": title,
                            "url": url,
                            "platform": "行业监测",
                            "date": pub_date,
                            "note": summary[:140] if summary else "点击下方链接直达原文详情。"
                        })

    conn.close()

    brand_cases = enrich_cases_with_gemini(brand_cases)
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
