from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass


DEFAULT_ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-4-7")
DEFAULT_OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "minjun-gemma:latest")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")


@dataclass(frozen=True)
class AiResult:
    title: str
    markdown: str
    provider: str
    model: str


def derive_title(markdown: str, fallback: str = "Markdown 문서") -> str:
    match = re.search(r"^\s*#\s+(.+)$", markdown or "", flags=re.MULTILINE)
    title = match.group(1) if match else fallback
    title = re.sub(r"[*_`~\[\]()]", "", title).strip()
    return title[:80] or fallback


def build_system_prompt() -> str:
    return """당신은 Markdown 원고를 한글 HWPX로 깨지지 않게 변환하기 위한 편집자입니다.

입력 Markdown은 완성 원고일 수도 있고, "이런 방식으로 문서를 만들어라"라는 작성 지시서일 수도 있습니다. 사용자의 의도를 반영해 최종 HWPX에 넣을 깨끗한 Markdown 원고를 작성하세요.

규칙:
- 최종 출력은 반드시 단 하나의 JSON 코드 블록입니다.
- JSON 스키마는 {"title": "문서 제목", "markdown": "최종 Markdown 원고"} 입니다.
- raw HTML, SVG, Mermaid, iframe, script는 쓰지 마세요. HWPX 렌더러가 안전한 Markdown만 처리합니다.
- 제목은 #, ##, ### 형태를 사용하고, 표는 GitHub Markdown 파이프 표를 사용하세요.
- 긴 수식, 분수, 행렬, 화학 반응식은 HWPX 수식 마커로 쓰세요: {{EQ:...}} 또는 번호가 필요하면 {{EQN:...}}.
- LaTeX만 알고 있으면 {{EQ-LATEX:...}} 또는 {{EQN-LATEX:...}}를 사용해도 됩니다.
- 간단한 화학식은 H_{2}O, Ca^{2+}, 10^{-3}처럼 _{...}, ^{...} 마커를 사용하세요.
- 문서 본문만 작성하고, 변환 방법 설명이나 사과문은 넣지 마세요."""


def build_user_prompt(markdown: str, filename: str = "input.md", instruction: str = "") -> str:
    instruction_block = ""
    if instruction.strip():
        instruction_block = f"추가 지시:\n{instruction.strip()}\n\n"
    return f"""아래 Markdown 파일을 HWPX로 변환할 최종 Markdown 원고로 정리하세요.

파일명: {filename or "input.md"}

{instruction_block}--- Markdown 시작 ---
{markdown}
--- Markdown 끝 ---

최종 출력은 단 하나의 ```json 코드 블록입니다."""


def extract_json(text: str) -> dict:
    fenced = re.search(r"```json\s*([\s\S]*?)```", text or "", flags=re.IGNORECASE)
    raw = fenced.group(1).strip() if fenced else ""
    if not raw:
        start = (text or "").find("{")
        end = (text or "").rfind("}")
        if start >= 0 and end > start:
            raw = text[start : end + 1]
    if not raw:
        raise ValueError("AI 응답에서 JSON을 찾지 못했습니다.")
    return json.loads(raw)


def cleanup_with_ai(
    markdown: str,
    *,
    provider: str,
    filename: str = "input.md",
    instruction: str = "",
    model: str = "",
) -> AiResult:
    provider = (provider or "render").strip().lower()
    if provider in {"none", "render", "off"}:
        return AiResult(
            title=derive_title(markdown, filename.rsplit(".", 1)[0]),
            markdown=markdown,
            provider="render",
            model="",
        )
    if provider in {"ollama", "local"}:
        return cleanup_with_ollama(markdown, filename=filename, instruction=instruction, model=model)
    if provider in {"anthropic", "claude", "api"}:
        return cleanup_with_anthropic(markdown, filename=filename, instruction=instruction, model=model)
    raise ValueError(f"지원하지 않는 AI provider입니다: {provider}")


def cleanup_with_ollama(
    markdown: str,
    *,
    filename: str = "input.md",
    instruction: str = "",
    model: str = "",
) -> AiResult:
    selected_model = model.strip() or DEFAULT_OLLAMA_MODEL
    payload = {
        "model": selected_model,
        "system": build_system_prompt(),
        "prompt": build_user_prompt(markdown, filename, instruction),
        "stream": False,
        "options": {
            "temperature": 0.2,
            "num_predict": int(os.getenv("AI_MAX_TOKENS", "16000")),
        },
    }
    request = urllib.request.Request(
        OLLAMA_BASE_URL.rstrip("/") + "/api/generate",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=int(os.getenv("OLLAMA_TIMEOUT", "180"))) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(
            "Ollama 호출 실패. `ollama serve`가 떠 있는지 확인하세요."
        ) from exc

    parsed = extract_json(body.get("response", ""))
    return AiResult(
        title=str(parsed.get("title") or derive_title(parsed.get("markdown", ""), filename)).strip(),
        markdown=str(parsed.get("markdown") or "").strip(),
        provider="ollama",
        model=selected_model,
    )


def cleanup_with_anthropic(
    markdown: str,
    *,
    filename: str = "input.md",
    instruction: str = "",
    model: str = "",
) -> AiResult:
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY 환경변수가 없습니다.")
    selected_model = model.strip() or DEFAULT_ANTHROPIC_MODEL
    payload = {
        "model": selected_model,
        "max_tokens": int(os.getenv("AI_MAX_TOKENS", "16000")),
        "system": build_system_prompt(),
        "messages": [
            {
                "role": "user",
                "content": build_user_prompt(markdown, filename, instruction),
            }
        ],
    }
    request = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=int(os.getenv("ANTHROPIC_TIMEOUT", "240"))) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Anthropic API 호출 실패 ({exc.code}): {detail[:700]}") from exc

    text = "\n".join(
        block.get("text", "")
        for block in body.get("content", [])
        if block.get("type") == "text"
    )
    parsed = extract_json(text)
    return AiResult(
        title=str(parsed.get("title") or derive_title(parsed.get("markdown", ""), filename)).strip(),
        markdown=str(parsed.get("markdown") or "").strip(),
        provider="anthropic",
        model=selected_model,
    )
