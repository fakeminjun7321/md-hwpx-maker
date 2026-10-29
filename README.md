> **📦 이 저장소는 [hwpx-python-tools](https://github.com/fakeminjun7321/hwpx-python-tools/tree/main/md-hwpx-maker)로 옮겨졌습니다.** 커밋 히스토리도 함께 옮겨졌고, 이 저장소는 더 이상 업데이트되지 않습니다.

# Markdown → HWPX Maker

Markdown 파일을 한글 `.hwpx`로 변환하는 독립 프로젝트입니다.

## 빠른 실행

```bash
cd /Users/minjun/구민준/extra/바이브코딩/md-hwpx-maker
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

샘플 변환:

```bash
.venv/bin/python -m md_hwpx.cli samples/example.md -o samples/example.hwpx
```

웹 UI:

```bash
.venv/bin/python app.py
```

브라우저에서 `http://127.0.0.1:5055`를 엽니다.

## AI 사용

원문 그대로 변환:

```bash
.venv/bin/python -m md_hwpx.cli input.md -o output.hwpx --ai render
```

로컬 Ollama로 정리 후 변환:

```bash
ollama serve
.venv/bin/python -m md_hwpx.cli input.md -o output.hwpx --ai ollama --model minjun-gemma:latest
```

Anthropic API로 정리 후 변환:

```bash
cp .env.example .env
# .env에 ANTHROPIC_API_KEY를 넣기
.venv/bin/python -m md_hwpx.cli input.md -o output.hwpx --ai anthropic
```

## Markdown 규칙

- 제목: `#`, `##`, `###`
- 표: GitHub Markdown 파이프 표
- 아래첨자: `H_{2}O`
- 위첨자: `10^{-3}`, `Ca^{2+}`
- 수식 객체: `{{EQ:{a+b} over {c+d}}}`
- 번호 수식: `{{EQN:x^2 + y^2 = z^2}}`
- 흔한 LaTeX: `{{EQ-LATEX:\frac{x+1}{x-1}}}`

생성 후 ZIP 구조, XML 파싱, `mimetype`, 남은 수식 마커를 검사해서 깨진 HWPX를 최대한 막습니다.
