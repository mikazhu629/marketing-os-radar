#!/usr/bin/env python3
"""
marketing-os-radar/scripts/export_daily_feed.py (v6.0 · 品牌总监精选版)
1. 严格时间新鲜度过滤：直接剔除超过 14 天的历史旧文（彻底杜绝 2014/2021/2022 过时内容混入）；
2. AI 严格精选 Top 5 优秀营销案例（宁缺毋滥，自动踢掉普通资讯/水文），并按「品牌 + 动作 + 类型 + Strategy Review + 批判性判断与证据局限 + 工作启发」结构化输出；
3. 16 家光储竞品动态自动打上「动作类型」标签（新品发布 / 标杆项目 / 品牌战役 / 展会渠道 / 海外布局），全部保留可点击原文链接。
"""

import datetime
import glob
import json
import os
import re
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
    "证券之星", "东方财富", "对外投资", "专利授权", "ETF", "开盘涨", "上涨", "下跌", "财报", "股价"
]


def is_noise(title: str) -> bool:
    return any(w in title for w in NOISE_WORDS)


def parse_date_safe(raw: str):
    if not raw:
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(raw))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def is_recent(raw_date: str, max_days: int = 14) -> bool:
    d = parse_date_safe(raw_date)
    if d is None:
        return True
    delta = (datetime.date.today() - d).days
    return -1 <= delta <= max_days


def classify_comp_action(title: str) -> str:
    t = title.lower()
    if any(k in t for k in ("新品", "发布", "推出", "launch", "unveil", "首秀", "能效", "技术")):
        return "新品/技术"
    if any(k in t for k in ("中标", "签约", "项目", "电站", "入围", "并网", "实践", "gw", "mw")):
        return "标杆项目"
    if any(k in t for k in ("展会", "论坛", "峰会", "亮相", "大会", "snec", "intersolar")):
        return "展会/发声"
    if any(k in t for k in ("海外", "澳洲", "欧洲", "中东", "全球", "出海", "linkedin")):
        return "海外布局"
    return "品牌/动态"


def curate_and_analyze_cases_with_gemini(raw_cases):
    api_key = os.environ.get("AI_API_KEY", "").strip()
    if not api_key or not raw_cases:
        return raw_cases[:5]
    model = os.environ.get("AI_MODEL", "gemini-3.5-flash-lite").replace("gemini/", "").strip() or "gemini-3.5-flash-lite"
    candidates = raw_cases[:18]
    lines = "\n".join([f"[{i}] ({c['date']}) {c['title']} | 来源:{c.get('sourceName','')}" for i, c in enumerate(candidates)])
    prompt = (
        "你是一位拥有15年经验的全球品牌营销总监，正在为客户筛选【每日高水准品牌营销案例库】。\n"
        "请从下面候选列表中**严格精选 3 到 5 个最具品牌战略价值、创意打法或视觉/体验启发的优秀案例**（坚决淘汰普通人事变动、财报新闻、水文、过时八卦）。\n"
        "严格输出纯 JSON 数组（不要 markdown 代码块），每项包含：\n"
        "- idx: 候选编号整数(0开始)\n"
        "- brand: 品牌名（如 Aesop伊索 / B站 / 耐克，简短准确）\n"
        "- action: 一句话概括品牌具体做了什么动作（15字内，如“西安/成都双城本土化空间设计”）\n"
        "- caseType: 营销类型（从以下选1个：整合 Campaign / 全球品牌本土化 / 视觉与设计美学 / 品牌社区与文化 / Branded Entertainment / B2B 破圈打法）\n"
        "- title: 提炼后的中文深度标题（格式：品牌：核心观点或策略命题）\n"
        "- goal: 1. 核心动作与商业背景（说明品牌具体做了什么、想解决什么问题，60字内）\n"
        "- distilled: 2. Strategy Review 策略机制拆解（为什么高明？拆解底层框架或机制，90字内）\n"
        "- excerpt: 3. 视觉、表达与执行看点（50字内）\n"
        "- logic: 4. 批判性判断与证据局限（客观指出潜在风险、适用边界与尚未核验的数据局限，80字内）\n"
        "- template: 5. 可迁移方法与工作启发（如何赋能品牌操盘、全球品牌治理或爱士惟/Solplanet 营销，80字内）\n\n"
        f"候选列表：\n{lines}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]).strip()
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        parsed = json.loads(text)
        curated = []
        if isinstance(parsed, list):
            for item in parsed[:5]:
                if not isinstance(item, dict):
                    continue
                idx = item.get("idx")
                base = candidates[idx] if isinstance(idx, int) and 0 <= idx < len(candidates) else candidates[0]
                curated.append({
                    "brand": str(item.get("brand") or ""),
                    "action": str(item.get("action") or ""),
                    "caseType": str(item.get("caseType") or "整合 Campaign"),
                    "category": str(item.get("caseType") or "整合 Campaign"),
                    "title": str(item.get("title") or base["title"]),
                    "url": base.get("url", ""),
                    "sourceName": base.get("sourceName", "精选营销案例"),
                    "platform": base.get("platform", "全平台"),
                    "date": base.get("date", datetime.date.today().isoformat()),
                    "goal": str(item.get("goal") or ""),
                    "distilled": str(item.get("distilled") or ""),
                    "excerpt": str(item.get("excerpt") or ""),
                    "logic": str(item.get("logic") or ""),
                    "template": str(item.get("template") or "")
                })
        if curated:
            print(f"[OK] AI curated & deeply analyzed {len(curated)} top brand cases.")
            return curated
    except Exception as exc:
        print(f"[WARN] AI curation skipped: {exc}")
    return raw_cases[:5]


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
    raw_brand_cases = []
    competitor_logs = {k: [] for k in BRAND_KEYWORDS}

    tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    for t in tables:
        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t})").fetchall()]
        if "title" not in cols:
            continue
        rows = cur.execute(f"SELECT * FROM {t} ORDER BY rowid DESC LIMIT 300").fetchall()
        for row in rows:
            rec = dict(zip(cols, row))
            title = (rec.get("title") or "").strip()
            url = (rec.get("url") or rec.get("link") or "").strip()
            summary = (rec.get("summary") or rec.get("description") or "").strip()
            feed_id = str(rec.get("feed_id") or rec.get("source_id") or rec.get("feed_name") or "").lower()
            raw_date = str(rec.get("published_at") or rec.get("created_at") or today)
            pub_date = (parse_date_safe(raw_date) or datetime.date.today()).isoformat()

            if not title or is_noise(title):
                continue
            # STRICT 14-day freshness gate (eliminates 2014/2021/2022 stale Google News hits!)
            if not is_recent(raw_date, max_days=14):
                continue

            is_case_feed = "brand-cases" in feed_id or any(
                d in url.lower() for d in ("socialbeta", "digitaling", "adquan", "brandstar", "thedrum", "adweek", "marketingdive", "campaignlive")
            )
            if is_case_feed:
                is_global = "global" in feed_id or any(d in url.lower() for d in ("thedrum", "adweek", "marketingdive", "campaignlive"))
                raw_brand_cases.append({
                    "title": title,
                    "url": url,
                    "summary": summary[:160] if summary else "",
                    "platform": "海外媒体" if is_global else "国内营销媒体",
                    "sourceName": "The Drum / Adweek / Campaign" if is_global else "品牌星球 / SocialBeta / 数英 / 广告门",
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
            elif len(hotspots) < 12:
                hotspots.append({
                    "title": title,
                    "url": url,
                    "platform": "公众号",
                    "heat": classify_comp_action(title),
                    "angle": summary[:100] if summary else "近14天光储行业动态，点击标题查看原文",
                    "date": pub_date
                })

            t_low = title.lower()
            for brand, kws in BRAND_KEYWORDS.items():
                if any(kw in t_low for kw in kws):
                    if len(competitor_logs[brand]) < 6:
                        competitor_logs[brand].append({
                            "title": title,
                            "url": url,
                            "platform": classify_comp_action(title),
                            "date": pub_date,
                            "note": summary[:140] if summary else "点击链接查看原文详情。"
                        })

    conn.close()

    curated_cases = curate_and_analyze_cases_with_gemini(raw_brand_cases)
    competitor_logs = {k: v for k, v in competitor_logs.items() if v}

    payload = {
        "updatedAt": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "hotspots": hotspots[:15],
        "brandCases": curated_cases,
        "competitorLogs": competitor_logs
    }

    with open("daily_feed.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"[OK] v6 daily_feed.json: {len(payload['hotspots'])} hotspots, {len(payload['brandCases'])} curated cases, {len(competitor_logs)} brands.")


if __name__ == "__main__":
    main()
