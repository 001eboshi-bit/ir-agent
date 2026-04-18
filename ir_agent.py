"""
日本株IR情報収集エージェント
TDnet / EDINET から当日の開示情報を取得し、Gemini で要約して Obsidian Vault に保存する。
"""

import json
import os
import time
import io
from datetime import datetime, date
from pathlib import Path

import requests
import pdfplumber

# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
EDINET_API_KEY = os.environ.get("EDINET_API_KEY", "")
VAULT_DIR = Path(os.environ.get("VAULT_DIR", "./obsidian_vault"))
CACHE_FILE = Path(".cache/processed_ids.json")

GEMINI_MODEL = "gemini-2.5-flash-lite-preview-06-17"
GEMINI_ENDPOINT = (
    f"https://generativelanguage.googleapis.com/v1beta/models"
    f"/{GEMINI_MODEL}:generateContent"
)

TDNET_BASE = "https://webapi.yanoshin.jp/webapi/tdnet/list/{date}.json"
EDINET_BASE = "https://disclosure.edinet-fsa.go.jp/api/v2/documents.json"

EDINET_TARGET_TYPES = {"120", "130", "140", "160"}
PDF_MAX_PAGES = 5
PDF_MAX_CHARS = 3000
REQUEST_INTERVAL = 1.0  # 秒


# ---------------------------------------------------------------------------
# ユーティリティ
# ---------------------------------------------------------------------------

def load_stocks() -> dict[str, str]:
    with open("stocks.json", encoding="utf-8") as f:
        return json.load(f)


def load_processed_ids() -> set[str]:
    if CACHE_FILE.exists():
        with open(CACHE_FILE, encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_processed_ids(ids: set[str]) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(ids), f, ensure_ascii=False, indent=2)


def today_str(fmt: str = "%Y%m%d") -> str:
    return date.today().strftime(fmt)


# ---------------------------------------------------------------------------
# TDnet
# ---------------------------------------------------------------------------

def fetch_tdnet(stocks: dict[str, str]) -> list[dict]:
    """当日の TDnet 開示から監視銘柄に該当するものを返す。"""
    url = TDNET_BASE.format(date=today_str("%Y%m%d"))
    try:
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[TDnet] APIエラー: {e}")
        return []

    items = data.get("items", []) if isinstance(data, dict) else data
    results = []
    for item in items:
        code = str(item.get("code", "")).strip()
        # TDnet の証券コードは末尾に 0 が付く場合があるため前4桁で照合
        if code[:4] in stocks:
            item["_matched_code"] = code[:4]
            item["_matched_company"] = stocks[code[:4]]
            results.append(item)
    print(f"[TDnet] {len(results)} 件ヒット")
    return results


def fetch_pdf_text(pdf_url: str) -> str:
    """TDnet PDF を取得してテキストを抽出する（最初5ページ・3000文字上限）。"""
    try:
        resp = requests.get(pdf_url, timeout=60)
        resp.raise_for_status()
        text_parts = []
        with pdfplumber.open(io.BytesIO(resp.content)) as pdf:
            for page in pdf.pages[:PDF_MAX_PAGES]:
                text = page.extract_text() or ""
                text_parts.append(text)
        full_text = "\n".join(text_parts)
        return full_text[:PDF_MAX_CHARS]
    except Exception as e:
        print(f"[PDF] 取得エラー ({pdf_url}): {e}")
        return ""


# ---------------------------------------------------------------------------
# EDINET
# ---------------------------------------------------------------------------

def fetch_edinet(stocks: dict[str, str]) -> list[dict]:
    """当日の EDINET 開示から監視銘柄・対象書類種別に該当するものを返す。"""
    if not EDINET_API_KEY:
        print("[EDINET] EDINET_API_KEY が未設定のためスキップ")
        return []

    params = {
        "date": today_str("%Y-%m-%d"),
        "type": 2,
        "Subscription-Key": EDINET_API_KEY,
    }
    try:
        resp = requests.get(EDINET_BASE, params=params, timeout=30)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        print(f"[EDINET] APIエラー: {e}")
        return []

    results = []
    results_list = data.get("results", [])
    company_names = list(stocks.values())

    for doc in results_list:
        doc_type = str(doc.get("docTypeCode", ""))
        if doc_type not in EDINET_TARGET_TYPES:
            continue
        filer = doc.get("filerName", "")
        matched_code = None
        for code, name in stocks.items():
            if name in filer or filer in name:
                matched_code = code
                break
        if matched_code:
            doc["_matched_code"] = matched_code
            doc["_matched_company"] = stocks[matched_code]
            results.append(doc)

    print(f"[EDINET] {len(results)} 件ヒット")
    return results


# ---------------------------------------------------------------------------
# Gemini 要約
# ---------------------------------------------------------------------------

def summarize(text: str, company: str, title: str) -> str:
    """Gemini API でIR情報を投資家向けに3〜5行で要約する。"""
    if not GEMINI_API_KEY:
        return "（GEMINI_API_KEY 未設定のため要約スキップ）"
    if not text.strip():
        return "（テキストなし）"

    prompt = (
        f"以下は {company} の IR 開示「{title}」の本文です。\n"
        "投資家向けに 3〜5 行で要約してください。\n"
        "数値（売上・利益・配当など）、株価へのインパクト（ポジティブ/ネガティブ）、"
        "重要な変化点を必ず含めてください。\n\n"
        f"{text}"
    )

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "maxOutputTokens": 512,
            "temperature": 0.3,
        },
    }
    try:
        resp = requests.post(
            GEMINI_ENDPOINT,
            params={"key": GEMINI_API_KEY},
            json=payload,
            timeout=60,
        )
        resp.raise_for_status()
        data = resp.json()
        return (
            data["candidates"][0]["content"]["parts"][0]["text"].strip()
        )
    except Exception as e:
        print(f"[Gemini] 要約エラー: {e}")
        return f"（要約失敗: {e}）"


# ---------------------------------------------------------------------------
# Obsidian ノート書き込み
# ---------------------------------------------------------------------------

def note_path(code: str, company: str, date_str: str) -> Path:
    safe_company = company.replace("/", "・").replace("\\", "・")
    return VAULT_DIR / "IR" / f"{code}_{safe_company}" / f"{date_str}.md"


def daily_summary_path(date_str: str) -> Path:
    return VAULT_DIR / "IR" / "_daily" / f"{date_str}.md"


def frontmatter(company: str, code: str, date_str: str) -> str:
    return (
        "---\n"
        f"company: {company}\n"
        f"code: {code}\n"
        f"date: {date_str}\n"
        f"tags: [IR, 日本株, \"{code}\"]\n"
        "---\n\n"
    )


def append_to_note(path: Path, block: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "a" if path.exists() else "w"
    with open(path, mode, encoding="utf-8") as f:
        if mode == "w":
            # 新規ファイルにフロントマターを書く（パスから情報を復元）
            parts = path.parent.name.split("_", 1)
            code = parts[0] if len(parts) >= 1 else ""
            company = parts[1] if len(parts) >= 2 else ""
            f.write(frontmatter(company, code, path.stem))
        f.write(block + "\n")


def build_entry_block(time_str: str, title: str, link: str, summary: str) -> str:
    return (
        f"### {time_str} | {title}\n\n"
        f"- **ソース**: [{link}]({link})\n\n"
        f"{summary}\n\n"
        "---\n"
    )


def update_daily_summary(
    date_str: str,
    entries: list[dict],
) -> None:
    path = daily_summary_path(date_str)
    path.parent.mkdir(parents=True, exist_ok=True)

    # テーブルヘッダ
    table_lines = [
        f"# IR 日次サマリ {date_str}\n",
        "| 時刻 | 銘柄コード | 企業名 | タイトル | ソース |",
        "| --- | --- | --- | --- | --- |",
    ]
    for e in entries:
        table_lines.append(
            f"| {e['time']} | {e['code']} | {e['company']} "
            f"| {e['title']} | [リンク]({e['link']}) |"
        )

    summary_sections = ["\n\n## 各銘柄の要約\n"]
    for e in entries:
        summary_sections.append(
            f"### {e['code']} {e['company']} — {e['title']}\n\n"
            f"{e['summary']}\n"
        )

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(table_lines))
        f.write("\n".join(summary_sections))

    print(f"[Obsidian] 日次サマリ更新: {path}")


# ---------------------------------------------------------------------------
# メイン処理
# ---------------------------------------------------------------------------

def process_tdnet_items(
    items: list[dict],
    processed_ids: set[str],
    date_str: str,
) -> list[dict]:
    collected = []
    for item in items:
        item_id = str(item.get("id", item.get("seqno", "")))
        if item_id in processed_ids:
            continue

        code = item["_matched_code"]
        company = item["_matched_company"]
        title = item.get("title", item.get("headline", "（タイトル不明）"))
        pdf_url = item.get("url", item.get("pdf_url", ""))
        published_at = item.get("pubdate", item.get("datetime", ""))
        time_str = published_at[11:16] if len(published_at) >= 16 else "--:--"

        print(f"[TDnet] 処理中: {code} {company} / {title}")

        text = fetch_pdf_text(pdf_url) if pdf_url else ""
        time.sleep(REQUEST_INTERVAL)

        summary = summarize(text, company, title)
        time.sleep(REQUEST_INTERVAL)

        entry = {
            "id": item_id,
            "code": code,
            "company": company,
            "title": title,
            "link": pdf_url,
            "time": time_str,
            "summary": summary,
            "source": "TDnet",
        }

        note = note_path(code, company, date_str)
        block = build_entry_block(time_str, title, pdf_url, summary)
        append_to_note(note, block)
        print(f"[Obsidian] 書き込み: {note}")

        processed_ids.add(item_id)
        collected.append(entry)

    return collected


def process_edinet_items(
    docs: list[dict],
    processed_ids: set[str],
    date_str: str,
) -> list[dict]:
    collected = []
    for doc in docs:
        doc_id = doc.get("docID", "")
        if doc_id in processed_ids:
            continue

        code = doc["_matched_code"]
        company = doc["_matched_company"]
        title = doc.get("docDescription", doc.get("docTypeCode", ""))
        link = f"https://disclosure.edinet-fsa.go.jp/E01EW/BLMainController.jsp?uji.verb=W1E63021IndexView&uji.bean=ee.bean.W1E63021.EEW1E63021Bean&TID=W1E63021&PID=W1E63021&SESSIONKEY=&lgKbn=2&dflg=0&iflg=0&dispKbn=1&docId={doc_id}"

        print(f"[EDINET] 処理中: {code} {company} / {title}")

        # EDINET は PDF 取得に別途エンドポイントが必要なため本文なしで要約
        summary = summarize("", company, title)
        time.sleep(REQUEST_INTERVAL)

        entry = {
            "id": doc_id,
            "code": code,
            "company": company,
            "title": title,
            "link": link,
            "time": "--:--",
            "summary": summary,
            "source": "EDINET",
        }

        note = note_path(code, company, date_str)
        block = build_entry_block("--:--", title, link, summary)
        append_to_note(note, block)
        print(f"[Obsidian] 書き込み: {note}")

        processed_ids.add(doc_id)
        collected.append(entry)

    return collected


def main() -> None:
    date_str = today_str("%Y-%m-%d")
    print(f"=== IR Agent 開始: {date_str} ===")

    stocks = load_stocks()
    processed_ids = load_processed_ids()

    all_entries: list[dict] = []

    # TDnet
    tdnet_items = fetch_tdnet(stocks)
    time.sleep(REQUEST_INTERVAL)
    all_entries += process_tdnet_items(tdnet_items, processed_ids, date_str)

    # EDINET
    edinet_docs = fetch_edinet(stocks)
    time.sleep(REQUEST_INTERVAL)
    all_entries += process_edinet_items(edinet_docs, processed_ids, date_str)

    # 日次サマリ更新
    if all_entries:
        update_daily_summary(date_str, all_entries)

    save_processed_ids(processed_ids)
    print(f"=== IR Agent 完了: {len(all_entries)} 件処理 ===")


if __name__ == "__main__":
    main()
