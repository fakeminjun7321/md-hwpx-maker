from __future__ import annotations

import io
import os
import re
from datetime import datetime

from flask import Flask, Response, request, send_file

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover
    load_dotenv = None

from md_hwpx.ai import cleanup_with_ai
from md_hwpx.renderer import render_hwpx_bytes


if load_dotenv is not None:
    load_dotenv()

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = int(os.getenv("MAX_UPLOAD_MB", "5")) * 1024 * 1024


PAGE = """
<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Markdown → HWPX</title>
  <style>
    :root { color-scheme: light; font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif; }
    body { margin: 0; background: #f7f7f8; color: #1d1d1f; }
    main { max-width: 840px; margin: 0 auto; padding: 40px 20px; }
    h1 { margin: 0 0 8px; font-size: 30px; letter-spacing: 0; }
    p { line-height: 1.6; }
    form { background: white; border: 1px solid #e5e5ea; border-radius: 8px; padding: 22px; margin-top: 22px; }
    label { display: block; font-weight: 700; margin: 18px 0 8px; }
    input[type="file"], textarea, select, input[type="text"] { width: 100%; box-sizing: border-box; font: inherit; border: 1px solid #d1d1d6; border-radius: 6px; padding: 10px; background: white; }
    textarea { min-height: 110px; resize: vertical; }
    .row { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
    .hint { color: #636366; font-size: 14px; margin-top: 4px; }
    button { margin-top: 22px; border: 0; border-radius: 6px; background: #111827; color: white; padding: 12px 16px; font: inherit; font-weight: 700; cursor: pointer; }
    .notice { background: #eef6ff; border: 1px solid #bfdbfe; border-radius: 8px; padding: 12px 14px; color: #1e3a8a; }
    @media (max-width: 680px) { .row { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
<main>
  <h1>Markdown → HWPX</h1>
  <p>Markdown 파일을 한글 HWPX로 변환합니다. 원문 그대로 변환하거나, Ollama/Anthropic으로 먼저 정리할 수 있습니다.</p>
  <p class="notice">화학식은 <code>H_{2}O</code>, 수식은 <code>{{EQ:{a+b} over {c+d}}}</code>처럼 쓰면 HWPX에서 깨지지 않게 처리합니다.</p>
  <form action="/convert" method="post" enctype="multipart/form-data">
    <label>Markdown 파일</label>
    <input type="file" name="markdown" accept=".md,.markdown,.txt,text/markdown,text/plain" required>

    <label>AI 처리</label>
    <select name="provider">
      <option value="render">AI 없이 원문 그대로 변환</option>
      <option value="ollama">로컬 Ollama로 정리 후 변환</option>
      <option value="anthropic">Anthropic API로 정리 후 변환</option>
    </select>
    <p class="hint">로컬 AI는 Ollama가 켜져 있어야 합니다. API 방식은 .env의 ANTHROPIC_API_KEY를 사용합니다.</p>

    <div class="row">
      <div>
        <label>모델명</label>
        <input type="text" name="model" placeholder="예: minjun-gemma:latest 또는 claude-opus-4-7">
      </div>
      <div>
        <label>글꼴</label>
        <select name="font">
          <option value="Malgun Gothic">맑은 고딕</option>
          <option value="Nanum Gothic">나눔고딕</option>
          <option value="Nanum Myeongjo">나눔명조</option>
          <option value="함초롬바탕">함초롬바탕</option>
        </select>
      </div>
    </div>

    <label>AI 추가 지시</label>
    <textarea name="instruction" placeholder="예: 보고서 문체로 정리하고, 표는 유지하고, 복잡한 수식은 {{EQ:...}}로 바꿔줘"></textarea>

    <button type="submit">HWPX 생성</button>
  </form>
</main>
</body>
</html>
"""


def safe_filename(name: str) -> str:
    stem = re.sub(r"\.[^.]+$", "", name or "document")
    stem = re.sub(r'[\\/:*?"<>|\s]+', "_", stem).strip("._")
    return (stem or "document")[:60]


@app.get("/")
def index() -> str:
    return PAGE


@app.post("/convert")
def convert():
    upload = request.files.get("markdown")
    if not upload:
        return Response("Markdown 파일이 없습니다.", status=400)

    raw = upload.read().decode("utf-8", errors="replace")
    provider = request.form.get("provider", "render")
    model = request.form.get("model", "")
    instruction = request.form.get("instruction", "")
    font = request.form.get("font", "Malgun Gothic")

    try:
        ai_result = cleanup_with_ai(
            raw,
            provider=provider,
            filename=upload.filename or "input.md",
            instruction=instruction,
            model=model,
        )
        data = render_hwpx_bytes(ai_result.markdown, title=ai_result.title, font_face=font)
    except Exception as exc:
        return Response(f"변환 실패:\n{exc}", status=500, mimetype="text/plain; charset=utf-8")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{safe_filename(ai_result.title or upload.filename)}_{stamp}.hwpx"
    return send_file(
        io.BytesIO(data),
        mimetype="application/hwp+zip",
        as_attachment=True,
        download_name=filename,
    )


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5055"))
    app.run(host="127.0.0.1", port=port, debug=False)
