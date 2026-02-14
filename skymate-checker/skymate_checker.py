#!/usr/bin/env python3
"""
SkyMate (スカイメイト) 空席チェッカー

ANA国内線のスカイメイト運賃の空席状況を取得・表示するプログラムです。
スカイメイトは満12歳以上25歳以下を対象としたANAの当日割引運賃です。

使い方:
    python skymate_checker.py --from HND --to CTS --date 2026-03-01
    python skymate_checker.py --from HND --to CTS  # 当日
    python skymate_checker.py --list-airports
"""

import argparse
import sys
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup

# ANA国内線の主要空港コード
AIRPORTS = {
    "HND": "東京(羽田)",
    "NRT": "東京(成田)",
    "CTS": "札幌(新千歳)",
    "ITM": "大阪(伊丹)",
    "KIX": "大阪(関西)",
    "FUK": "福岡",
    "OKA": "沖縄(那覇)",
    "NGO": "名古屋(中部)",
    "SDJ": "仙台",
    "HIJ": "広島",
    "KOJ": "鹿児島",
    "KMJ": "熊本",
    "NGS": "長崎",
    "OIT": "大分",
    "MYJ": "松山",
    "TAK": "高松",
    "KMI": "宮崎",
    "TKS": "徳島",
    "AOJ": "青森",
    "AKJ": "旭川",
    "MMB": "女満別",
    "OBO": "帯広",
    "KUH": "釧路",
    "HKD": "函館",
    "SHM": "南紀白浜",
    "IWJ": "萩・石見",
    "ISG": "石垣",
    "MMY": "宮古",
    "UBJ": "山口宇部",
    "IZO": "出雲",
    "TOY": "富山",
    "NTQ": "能登",
    "OKJ": "岡山",
    "GAJ": "山形",
    "AXT": "秋田",
    "SYO": "庄内",
}

# ANA国内線の空席照会URL
ANA_AVAILABILITY_URL = "https://www.ana.co.jp/fs/dom/jp/reservation/fetFareAvailabilityJson.json"

# 空席状況の表示マーク
SEAT_STATUS = {
    "available": "○ 空席あり",
    "few": "△ 残りわずか",
    "unavailable": "× 満席",
    "unknown": "- 不明",
}


def get_airport_name(code: str) -> str:
    """空港コードから空港名を返す"""
    return AIRPORTS.get(code.upper(), code.upper())


def list_airports():
    """対応空港の一覧を表示する"""
    print("\n=== ANA国内線 対応空港一覧 ===\n")
    print(f"{'コード':<6} {'空港名'}")
    print("-" * 30)
    for code, name in sorted(AIRPORTS.items(), key=lambda x: x[1]):
        print(f"  {code:<6} {name}")
    print()


def parse_seat_status(status_text: str) -> str:
    """空席状況のテキストをパースする"""
    if not status_text:
        return SEAT_STATUS["unknown"]
    text = status_text.strip()
    if text in ("○", "OK", "空席あり"):
        return SEAT_STATUS["available"]
    elif text in ("△", "残席わずか", "残りわずか"):
        return SEAT_STATUS["few"]
    elif text in ("×", "満席", "FULL", "キャンセル待ち"):
        return SEAT_STATUS["unavailable"]
    return f"  {text}"


def fetch_availability(departure: str, arrival: str, date: str) -> list[dict]:
    """
    ANA国内線の空席情報を取得する

    Args:
        departure: 出発空港コード (例: HND)
        arrival: 到着空港コード (例: CTS)
        date: 搭乗日 (YYYY-MM-DD形式)

    Returns:
        便ごとの空席情報のリスト
    """
    dep = departure.upper()
    arr = arrival.upper()

    date_obj = datetime.strptime(date, "%Y-%m-%d")
    date_str = date_obj.strftime("%Y%m%d")

    session = requests.Session()
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ja,en-US;q=0.7,en;q=0.3",
        "Referer": "https://www.ana.co.jp/ja/jp/",
    })

    # ANA国内線の空席照会ページを取得
    search_url = (
        "https://www.ana.co.jp/ja/jp/book-plan/fare/domestic/skymate/"
    )

    flights = []

    try:
        # まずスカイメイトページにアクセスしてセッションを確立
        print(f"ANA空席情報を取得中... ({get_airport_name(dep)} → {get_airport_name(arr)})")
        resp = session.get(search_url, timeout=15)
        resp.raise_for_status()

        # 空席照会APIにリクエスト
        params = {
            "depAirportCd": dep,
            "arrAirportCd": arr,
            "depDate": date_str,
            "cabinType": "Y",  # エコノミー
            "adultNum": "1",
            "childNum": "0",
            "infantNum": "0",
            "tripType": "1",  # 片道
        }

        api_resp = session.get(ANA_AVAILABILITY_URL, params=params, timeout=15)

        if api_resp.status_code == 200:
            flights = parse_json_response(api_resp)
        else:
            # JSONが取得できない場合、HTMLページからスクレイピング
            flights = scrape_html_availability(session, dep, arr, date_str)

    except requests.exceptions.ConnectionError:
        print("エラー: ANAのサーバーに接続できません。ネットワーク接続を確認してください。")
        return []
    except requests.exceptions.Timeout:
        print("エラー: 接続がタイムアウトしました。しばらく時間を置いてお試しください。")
        return []
    except requests.exceptions.RequestException as e:
        print(f"エラー: リクエストに失敗しました: {e}")
        return []

    return flights


def parse_json_response(response: requests.Response) -> list[dict]:
    """JSONレスポンスをパースして便情報リストを返す"""
    flights = []
    try:
        data = response.json()

        if not data:
            return flights

        # レスポンス構造に応じてパース
        flight_list = data if isinstance(data, list) else data.get("flights", data.get("flightList", []))

        for flight_data in flight_list:
            flight = {
                "flight_no": flight_data.get("flightNo", flight_data.get("flight_no", "")),
                "departure_time": flight_data.get("depTime", flight_data.get("departure_time", "")),
                "arrival_time": flight_data.get("arrTime", flight_data.get("arrival_time", "")),
                "aircraft": flight_data.get("aircraftType", flight_data.get("aircraft", "")),
                "skymate_status": "unknown",
                "skymate_fare": "",
            }

            # スカイメイト運賃の空席状況を探す
            fares = flight_data.get("fareList", flight_data.get("fares", []))
            for fare in fares:
                fare_name = fare.get("fareName", fare.get("name", ""))
                if "スカイメイト" in fare_name or "skymate" in fare_name.lower():
                    status = fare.get("seatAvailability", fare.get("status", ""))
                    flight["skymate_status"] = status
                    flight["skymate_fare"] = fare.get("fareAmount", fare.get("price", ""))
                    break

            flights.append(flight)
    except (ValueError, KeyError):
        pass

    return flights


def scrape_html_availability(session: requests.Session, dep: str, arr: str, date: str) -> list[dict]:
    """HTMLページから空席情報をスクレイピングする"""
    flights = []

    # ANA国内線予約ページでの空席検索
    search_url = "https://www.ana.co.jp/ja/jp/book-plan/reservation/domestic/search/"
    params = {
        "SelDep": dep,
        "SelArr": arr,
        "SelDate": date,
        "SelAdult": "1",
        "SelType": "OW",
    }

    try:
        resp = session.get(search_url, params=params, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        # フライト情報テーブルを探す
        flight_rows = soup.select(
            "table.flight-result tr, "
            ".flight-list-item, "
            ".resultTable tr, "
            "[class*='flight'] tr, "
            ".fareTable tr"
        )

        for row in flight_rows:
            cols = row.find_all(["td", "div"])
            if len(cols) < 3:
                continue

            flight = extract_flight_from_row(cols)
            if flight and flight.get("flight_no"):
                flights.append(flight)

    except requests.exceptions.RequestException:
        pass

    return flights


def extract_flight_from_row(cols) -> dict:
    """HTMLの行要素からフライト情報を抽出する"""
    flight = {
        "flight_no": "",
        "departure_time": "",
        "arrival_time": "",
        "aircraft": "",
        "skymate_status": "unknown",
        "skymate_fare": "",
    }

    for col in cols:
        text = col.get_text(strip=True)
        classes = " ".join(col.get("class", []))

        # 便名
        if "NH" in text or "flight" in classes.lower():
            flight["flight_no"] = text
        # 時刻
        elif ":" in text and len(text) <= 5:
            if not flight["departure_time"]:
                flight["departure_time"] = text
            else:
                flight["arrival_time"] = text
        # スカイメイト空席状況
        if "skymate" in classes.lower() or "スカイメイト" in text:
            status_elem = col.find(["span", "img", "div"])
            if status_elem:
                alt = status_elem.get("alt", "")
                flight["skymate_status"] = alt if alt else status_elem.get_text(strip=True)
            else:
                flight["skymate_status"] = text

    return flight


def display_results(flights: list[dict], departure: str, arrival: str, date: str):
    """空席照会結果を表示する"""
    dep_name = get_airport_name(departure)
    arr_name = get_airport_name(arrival)

    print()
    print("=" * 70)
    print(f"  スカイメイト空席状況: {dep_name} → {arr_name}")
    print(f"  搭乗日: {date}")
    print("=" * 70)

    if not flights:
        print()
        print("  該当するフライト情報が取得できませんでした。")
        print()
        print("  考えられる原因:")
        print("    - 指定された区間にANA便が運航されていない")
        print("    - ANAのサイト構造が変更された")
        print("    - ネットワーク接続の問題")
        print()
        print("  以下のURLから直接確認することもできます:")
        print("  https://www.ana.co.jp/ja/jp/book-plan/fare/domestic/skymate/")
        print("=" * 70)
        return

    print()
    print(f"  {'便名':<12} {'出発':<8} {'到着':<8} {'機材':<10} {'スカイメイト空席':<16} {'運賃'}")
    print("  " + "-" * 66)

    for f in flights:
        status = parse_seat_status(f.get("skymate_status", "unknown"))
        fare = f.get("skymate_fare", "")
        fare_str = f"¥{fare:,}" if isinstance(fare, int) else (f"¥{fare}" if fare else "")

        print(
            f"  {f.get('flight_no', ''):<12} "
            f"{f.get('departure_time', ''):<8} "
            f"{f.get('arrival_time', ''):<8} "
            f"{f.get('aircraft', ''):<10} "
            f"{status:<16} "
            f"{fare_str}"
        )

    print()
    print("=" * 70)
    print("  ※ スカイメイトは当日空港でのみ購入可能な運賃です（満12歳〜25歳対象）")
    print("  ※ 空席状況はリアルタイムで変動します")
    print("=" * 70)
    print()


def main():
    parser = argparse.ArgumentParser(
        description="ANA スカイメイト空席チェッカー",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "使用例:\n"
            "  python skymate_checker.py --from HND --to CTS --date 2026-03-01\n"
            "  python skymate_checker.py --from HND --to OKA\n"
            "  python skymate_checker.py --list-airports\n"
        ),
    )

    parser.add_argument(
        "--from", dest="departure", type=str,
        help="出発空港コード (例: HND)",
    )
    parser.add_argument(
        "--to", dest="arrival", type=str,
        help="到着空港コード (例: CTS)",
    )
    parser.add_argument(
        "--date", type=str, default=None,
        help="搭乗日 (YYYY-MM-DD形式、省略時は当日)",
    )
    parser.add_argument(
        "--list-airports", action="store_true",
        help="対応空港コード一覧を表示",
    )

    args = parser.parse_args()

    if args.list_airports:
        list_airports()
        return

    if not args.departure or not args.arrival:
        parser.error("--from (出発空港) と --to (到着空港) を指定してください")

    dep = args.departure.upper()
    arr = args.arrival.upper()

    if dep not in AIRPORTS:
        print(f"警告: '{dep}' は登録済み空港コードにありません。そのまま使用します。")
    if arr not in AIRPORTS:
        print(f"警告: '{arr}' は登録済み空港コードにありません。そのまま使用します。")

    if args.date:
        try:
            date_obj = datetime.strptime(args.date, "%Y-%m-%d")
        except ValueError:
            parser.error("日付はYYYY-MM-DD形式で入力してください (例: 2026-03-01)")
            return
    else:
        date_obj = datetime.now()

    date_str = date_obj.strftime("%Y-%m-%d")

    # 過去日チェック
    if date_obj.date() < datetime.now().date():
        print("エラー: 過去の日付は指定できません。")
        sys.exit(1)

    # 2ヶ月以上先のチェック
    max_date = datetime.now() + timedelta(days=60)
    if date_obj.date() > max_date.date():
        print("警告: スカイメイトは当日空港での購入が基本です。空席情報が取得できない場合があります。")

    flights = fetch_availability(dep, arr, date_str)
    display_results(flights, dep, arr, date_str)


if __name__ == "__main__":
    main()
