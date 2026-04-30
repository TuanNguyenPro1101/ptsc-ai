import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_URL = os.getenv("DEMO_API_URL", "http://127.0.0.1:8000/api/query")
SESSION_ID = os.getenv("DEMO_SESSION_ID", f"demo-15q-{time.strftime('%Y%m%d-%H%M%S')}")
OUT_FILE = Path("docs/demo-15q-results.json")

QUESTIONS = [
    "Top 5 dự án có lợi nhuận cao nhất quý 1 năm 2024, kèm biên lợi nhuận và so sánh với kế hoạch",
    "Các dự án này đang phục vụ khách hàng nào? Khách hàng nào đang chiếm tỷ trọng doanh thu lớn nhất?",
    "Trong số các khách hàng vừa nêu, ai đang có công nợ billing chậm hoặc chưa thanh toán trên 30%?",
    "Dự án nào có chi phí tăng đột biến trên 20% so với tháng trước trong 6 tháng qua?",
    "Dự án nào đang trễ tiến độ trên 15% nhưng vẫn được billing bình thường - tức là đang billing không tương xứng với thực tế thi công?",
    "Tại sao doanh thu tháng 3 thấp hơn tháng 2 trong khi số lượng hợp đồng active không giảm?",
    "So sánh hiệu quả tài chính của 3 đơn vị Offshore, Onshore và Marine theo biên lợi nhuận và tốc độ thu hồi công nợ trong 2024",
    "Khách hàng nào đang mang lại lợi nhuận cao nhất nhưng có rủi ro mất doanh thu cao nhất - tức là vừa quan trọng vừa dễ tổn thương?",
    "Dựa trên tốc độ billing hiện tại, hợp đồng nào sẽ không hoàn thành thanh toán trước khi hết hạn hợp đồng?",
    "Trong toàn bộ portfolio dự án hiện tại, bao nhiêu % đang có lãi, bao nhiêu % hòa vốn, bao nhiêu % đang lỗ - phân theo đơn vị kinh doanh?",
    "Hợp đồng EPC nào có tỷ lệ chi phí trực tiếp trên doanh thu tốt nhất trong 12 tháng qua và đặc điểm chung của nhóm này là gì?",
    "Tạo báo cáo tóm tắt tình hình tài chính tháng này để tôi gửi lên ban giám đốc - bao gồm doanh thu, chi phí, lợi nhuận, top 3 dự án nổi bật và 3 rủi ro cần chú ý",
    "Nếu tỷ giá USD tăng 5%, ảnh hưởng thế nào đến lợi nhuận của các hợp đồng thanh toán bằng ngoại tệ hiện tại?",
    "Những hợp đồng có rủi ro cao nhất vừa phân tích - tạo danh sách task kiểm tra và giao cho bộ phận tài chính theo dõi tuần tới",
    "Nếu hôm nay là ngày họp giao ban cuối tháng, câu hỏi nào ban giám đốc thường hỏi ban tài chính nhất - và câu trả lời hiện tại là gì?",
]


def run() -> dict:
    results = []

    for idx, question in enumerate(QUESTIONS, 1):
        payload = json.dumps({"question": question, "session_id": SESSION_ID}, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            BASE_URL,
            data=payload,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        started = time.time()
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                body = json.loads(response.read().decode("utf-8"))
            sql = str(body.get("sql", "") or "")
            rows = body.get("rows", []) or []
            planner = body.get("planner", {}) or {}
            insight = body.get("insight", {}) or {}
            actions = insight.get("actions", []) if isinstance(insight, dict) else []

            ok = bool(sql.strip()) and isinstance(rows, list) and "insight" in body
            results.append(
                {
                    "id": idx,
                    "question": question,
                    "ok": ok,
                    "http_status": 200,
                    "latency_ms": int((time.time() - started) * 1000),
                    "rows": len(rows),
                    "intent": planner.get("intent", ""),
                    "mode": body.get("query_mode", ""),
                    "strategy": planner.get("strategy", ""),
                    "actions": len(actions) if isinstance(actions, list) else 0,
                    "error": "",
                }
            )
        except urllib.error.HTTPError as exc:
            err = exc.read().decode("utf-8", errors="ignore")
            results.append(
                {
                    "id": idx,
                    "question": question,
                    "ok": False,
                    "http_status": exc.code,
                    "latency_ms": int((time.time() - started) * 1000),
                    "rows": 0,
                    "intent": "",
                    "mode": "",
                    "strategy": "",
                    "actions": 0,
                    "error": err[:800],
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": idx,
                    "question": question,
                    "ok": False,
                    "http_status": 0,
                    "latency_ms": int((time.time() - started) * 1000),
                    "rows": 0,
                    "intent": "",
                    "mode": "",
                    "strategy": "",
                    "actions": 0,
                    "error": str(exc),
                }
            )

    return {
        "session_id": SESSION_ID,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "all_ok": all(item["ok"] for item in results),
        "passed": sum(1 for item in results if item["ok"]),
        "total": len(results),
        "results": results,
    }


if __name__ == "__main__":
    report = run()
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"all_ok": report["all_ok"], "passed": report["passed"], "total": report["total"]}, ensure_ascii=False))
