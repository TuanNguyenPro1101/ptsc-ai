"""Compare gpt-5.4-nano vs gpt-5.4-mini for hybrid SQL+RAG fusion narrative.

Runs 20 VN hybrid questions through the fusion prompt with both models and
produces a Markdown comparison table + aggregate metrics.

Usage:
    export OPENAI_API_KEY=sk-...
    python scripts/compare_fusion_models.py [--out docs/decisions/fusion-model-comparison-raw.txt]

Cost estimate: ~$0.30 for 20 questions × 2 models (gpt-4o at $2.50/1M input).
Manual step: after running, open the output and rate each response 1-5 for quality.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "backend")):
    if p not in sys.path:
        sys.path.insert(0, p)

# Questions: 15 from hybrid_eval + 5 additional hard VN cases
HYBRID_FIXTURE = ROOT / "tests" / "eval" / "hybrid_fixture.json"

EXTRA_QUESTIONS = [
    "Margin gộp quý này giảm bao nhiêu % so với kế hoạch và đâu là nguyên nhân chính từ chi phí nguyên vật liệu hay chi phí nhân công?",
    "Dự án nào có dòng tiền âm liên tục 3 tháng gần đây và điều khoản rút khỏi hợp đồng của chủ đầu tư trong trường hợp này là gì?",
    "Tốc độ tăng trưởng doanh thu theo tháng của từng kênh bán trong Q1 là bao nhiêu, và chính sách hoa hồng cho đại lý có thay đổi theo doanh số lũy kế không?",
    "Các công nợ phải thu nào đã quá hạn trên 90 ngày và quy trình xử lý nợ xấu theo quy chế tài chính nội bộ quy định gì?",
    "So sánh tỷ suất lợi nhuận gộp và ròng theo từng đơn vị kinh doanh trong 6 tháng qua — mức tối thiểu nào phải đạt để không kích hoạt cảnh báo ban giám đốc?",
]

# Fusion prompt (mirrors backend/fusion.py _FUSION_PROMPT_TEMPLATE)
_PROMPT = """\
Bạn là trợ lý phân tích doanh nghiệp. Hãy trả lời câu hỏi dưới đây bằng cách \
kết hợp kết quả SQL (dữ liệu định lượng) và các đoạn văn bản tài liệu (định tính).

Câu hỏi: {question}

Kết quả SQL:
(giả lập) Dữ liệu tổng hợp theo kỳ phân tích — 5 dòng mẫu từ cơ sở dữ liệu doanh nghiệp.

Đoạn tài liệu liên quan:
(giả lập) Điều khoản từ hợp đồng/quy chế liên quan đến chủ đề câu hỏi.

Yêu cầu:
- Trả lời mạch lạc bằng tiếng Việt.
- Trích dẫn số liệu cụ thể từ kết quả SQL.
- Trích dẫn nguồn tài liệu khi nhắc đến điều khoản/quy định.
- Không bịa số liệu ngoài kết quả SQL đã cung cấp.
"""

MODELS = ["gpt-5.4-nano-2026-03-17", "gpt-5.4-mini-2026-03-17"]
# Cost per 1M tokens (input, output) as of 2026
COST_PER_1M = {
    "gpt-5.4-nano-2026-03-17": (0.15, 0.60),
    "gpt-5.4-mini-2026-03-17": (2.50, 10.00),
}


def _call_model(client, model: str, question: str, max_tokens: int = 512) -> dict:
    prompt = _PROMPT.format(question=question)
    t0 = time.perf_counter()
    try:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            extra_body={"max_completion_tokens": max_tokens},
            temperature=0.2,
        )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        usage = resp.usage
        in_tok = usage.prompt_tokens
        out_tok = usage.completion_tokens
        in_cost, out_cost = COST_PER_1M[model]
        cost_usd = (in_tok * in_cost + out_tok * out_cost) / 1_000_000
        return {
            "text": (resp.choices[0].message.content or "").strip(),
            "latency_ms": elapsed_ms,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": round(cost_usd, 6),
            "error": "",
        }
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        return {"text": "", "latency_ms": elapsed_ms, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0, "error": str(exc)}


def main(out_path: str) -> None:
    try:
        from openai import OpenAI
        from config import settings
        api_key = str(getattr(settings, "OPENAI_API_KEY", "") or "").strip()
        if not api_key.startswith("sk-"):
            raise SystemExit("OPENAI_API_KEY not set or invalid. Export it before running this script.")
        client = OpenAI(api_key=api_key)
    except ImportError:
        raise SystemExit("openai package not found. Run: pip install openai")

    # Load questions
    questions: list[str] = []
    if HYBRID_FIXTURE.exists():
        fixture = json.loads(HYBRID_FIXTURE.read_text(encoding="utf-8"))
        questions = [q["text"] for q in fixture["questions"]]
    questions.extend(EXTRA_QUESTIONS)
    questions = questions[:20]  # cap at 20

    print(f"Running {len(questions)} questions × 2 models ({', '.join(MODELS)})...")
    print(f"Estimated cost: ~${0.001 * len(questions):.2f} (mini) + ~${0.015 * len(questions):.2f} (4o)\n")

    rows: list[dict] = []
    latencies: dict[str, list[int]] = {m: [] for m in MODELS}
    costs: dict[str, float] = {m: 0.0 for m in MODELS}
    pass_counts: dict[str, int] = {m: 0 for m in MODELS}

    for i, question in enumerate(questions, 1):
        print(f"Q{i:02d}: {question[:60]}...")
        row: dict = {"id": f"Q{i:02d}", "question": question[:80]}
        for model in MODELS:
            result = _call_model(client, model, question)
            key = "nano" if "nano" in model else "mini"
            passed = bool(result["text"] and not result["error"])
            row[f"{key}_pass"] = passed
            row[f"{key}_quality"] = ""  # fill manually after review
            row[f"{key}_latency_ms"] = result["latency_ms"]
            row[f"{key}_cost_usd"] = result["cost_usd"]
            row[f"{key}_text"] = result["text"]
            row[f"{key}_error"] = result["error"]
            if passed:
                pass_counts[model] += 1
            latencies[model].append(result["latency_ms"])
            costs[model] += result["cost_usd"]
            status = "OK" if passed else f"ERR:{result['error'][:40]}"
            print(f"  {model}: {status}  {result['latency_ms']}ms  ${result['cost_usd']:.4f}")
        rows.append(row)

    # Aggregates
    def _p95(vals: list[int]) -> int:
        if not vals:
            return 0
        s = sorted(vals)
        return s[int(len(s) * 0.95)]

    agg: dict[str, dict] = {}
    for model in MODELS:
        key = "nano" if "nano" in model else "mini"
        lats = latencies[model]
        agg[key] = {
            "accuracy": f"{pass_counts[model]}/{len(questions)}",
            "p50_ms": sorted(lats)[len(lats) // 2] if lats else 0,
            "p95_ms": _p95(lats),
            "total_cost_usd": round(costs[model], 4),
        }

    # Output
    lines: list[str] = []
    lines.append("# Fusion Model Comparison — Raw Results")
    lines.append(f"\nDate: {time.strftime('%Y-%m-%d')}")
    lines.append(f"Questions: {len(questions)}\n")

    # Aggregate table
    lines.append("## Aggregate metrics\n")
    lines.append("| Metric | gpt-5.4-nano (saving) | gpt-5.4-mini (standard) |")
    lines.append("|---|---|---|")
    for k in ["accuracy", "p50_ms", "p95_ms", "total_cost_usd"]:
        label = {"accuracy": "Accuracy", "p50_ms": "P50 latency (ms)", "p95_ms": "P95 latency (ms)", "total_cost_usd": "Total cost (USD)"}[k]
        lines.append(f"| {label} | {agg['nano'][k]} | {agg['mini'][k]} |")

    # Per-question table
    lines.append("\n## Per-question results\n")
    lines.append("| ID | Question (truncated) | nano_pass | mini_pass | nano_quality | mini_quality | nano_ms | mini_ms | nano_$ | mini_$ |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for row in rows:
        lines.append(
            f"| {row['id']} | {row['question'][:50]} | {row['nano_pass']} | {row['mini_pass']} "
            f"| {row['nano_quality']} | {row['mini_quality']} "
            f"| {row['nano_latency_ms']} | {row['mini_latency_ms']} "
            f"| ${row['nano_cost_usd']:.4f} | ${row['mini_cost_usd']:.4f} |"
        )

    # Full responses (for manual quality review)
    lines.append("\n## Full responses (for manual quality rating 1-5)\n")
    for row in rows:
        lines.append(f"### {row['id']}: {row['question'][:80]}\n")
        lines.append(f"**gpt-5.4-nano:**\n{row.get('nano_text', '')}\n")
        lines.append(f"**gpt-5.4-mini:**\n{row.get('mini_text', '')}\n")

    output = "\n".join(lines)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(output, encoding="utf-8")
    print(f"\nResults written to {out_path}")
    print("\n== Aggregates ==")
    for k, v in agg.items():
        print(f"  {k}: {v}")
    print("\nNext step: open the output file, rate each response 1-5 quality, fill")
    print("  the quality columns, then update docs/decisions/fusion-model-policy.md.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out",
        default=str(ROOT / "docs" / "decisions" / "fusion-model-comparison-raw.txt"),
    )
    args = parser.parse_args()
    main(args.out)
