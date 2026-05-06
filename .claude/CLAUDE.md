# DocTranslator Project State (2026-05-03)

## Completed: Phase 1-4

### PDF 翻译方案
- **pdf2zh (PDFMathTranslate)** 作为 PDF 格式输出的翻译引擎，已升级至 v2.8.2
- 通过 subprocess 调用独立 `.venv_pdf2zh` (Python 3.12) 中的 pdf2zh CLI
- 输出: `{filename}-mono.pdf` (仅译文) 和 `{filename}-dual.pdf` (双语对照)
- 水印去除: `--watermark-output-mode no_watermark`
- 文件压缩: PyMuPDF 字体子集化 + garbage=4 (~19MB → ~300KB, 98% 压缩)
- 粗体/颜色样式: pdf2zh 不支持样式保留，已决定放弃后处理

### 扫描件 PDF 支持
- `ScannedPdfProcessor.is_scanned()` — PyMuPDF 每页平均字符数 < 50 判为扫描件
- `ScannedPdfProcessor.ocr_preprocess()` — OCRmyPDF 添加隐藏文字层 (Tesseract)
- pdf2zh / Markdown / pdf2docx 路径均已集成扫描件预处理
- **已验证**: 4页中文扫描件 OCR → pdf2zh 翻译 → 双语 PDF (2026-05-03)

### Markdown 输出
- PDF→MD: PyMuPDF4LLM (标准) / Docling (表格最佳) / Marker (高精度, 需GPU)
- Word→MD: pandoc 提取 → 翻译 → .md
- 输出: 仅译文 (.md) / 双语对照 (原文 `>` 引用块 + 译文交替)

### PDF→Word 转换引擎
- pdf2docx (默认) — 格式细节好，速度快
- Docling — 表格/结构识别准，适合复杂版式

## Architecture
```
main.py → PyQt6 GUI → TaskManager (background thread)
                    → TranslateQueue (TM first, retry w/ backoff)
                    → Engine Adapters → API / local model
                    → OCR Engine → Parser → SegmentMerger → Exporter

                    ├── Word 输入: docx_inplace → 原地翻译 runs → .docx (100% 格式保留)
                    │     └── .doc 旧格式: Word COM 自动转 .docx 后同流程
                    ├── PDF→PDF:  pdf2zh subprocess → PDF (mono/dual, 格式保留)
                    │     └── 扫描件: OCRmyPDF 预处理 → pdf2zh
                    ├── PDF→Word: pdf2docx/Docling → temp DOCX → docx_inplace (格式保留)
                    │     └── 扫描件: OCRmyPDF 预处理 → 同上流程
                    ├── PDF→MD:   PyMuPDF4LLM / Docling / Marker → 翻译 → .md
                    ├── Word→MD:  pandoc → 翻译 → .md
                    └── Image:    classify → OCR + text overlay or skip

## What works (when deps installed)
- Drop PDF, detects text/scanned → 自动选择最佳路径
- PDF 格式输出: pdf_mono (仅译文) / pdf_bilingual (双语对照) via pdf2zh-next + RapidOCR
- Word 输入: .docx/.doc 原地翻译 (100% 格式保留), .doc 自动通过 Word COM 转为 .docx
- PDF→Word: pdf2docx/Docling 转换 → docx_inplace 原地翻译 (格式保留)
- PDF→MD: 3 种提取引擎 (PyMuPDF4LLM/Docling/Marker) → 翻译 → .md
- Word→MD: pandoc 提取 → 翻译 → .md
- Pure images: classify (UI screenshot? decorative? business?) → OCR + text overlay or skip
- Complex layout auto-detection with silent degradation
- API keys encrypted via Fernet in SQLite key_store
- Progress bar, pause/resume/cancel, quick preview, history
- All 7 engines implemented + TM + Glossary + Model Manager GUI

## Engine status
| Engine | Type | File | Status |
|--------|------|------|--------|
| DeepSeek | Cloud API | deepseek.py | Working |
| DeepL | Cloud API | deepl.py | Complete |
| Qwen (通义千问) | Cloud API | qwen.py | Complete |
| GLM (智谱) | Cloud API | glm.py | Complete |
| MiniMax | Cloud API | minimax.py | Complete |
| Ollama | Local HTTP | ollama.py | Complete |
| llama.cpp | Local GGUF | llama_cpp.py | Complete |

## Engine → pdf2zh service mapping
| DocTranslator | pdf2zh --service |
|---------------|------------------|
| deepseek | deepseek |
| qwen | qwen-mt |
| glm | zhipu |
| deepl | deepl |
| ollama | ollama |

## PDF→Word 转换引擎
| 引擎 | 特点 |
|------|------|
| pdf2docx (默认) | 格式细节好，速度快 |
| Docling | 表格/结构识别准，适合复杂版式 |

## Markdown 提取引擎
| 引擎 | 特点 |
|------|------|
| PyMuPDF4LLM (默认) | 标准模式，速度快 |
| Docling | IBM，表格/标题识别最佳 |
| Marker | 高精度，适合扫描件，需 GPU ~3GB 模型 |

## What's still stubs (Phase 5)
- None. 所有模块均已实现。

## Key file map
- Entry: main.py
- GUI: app/gui/main_window.py (MainWindow), settings.py (SettingsDialog), history.py, model_manager.py, editor.py (ReviewEditor), glossary.py (GlossaryDialog)
- Core: app/core/task_manager.py (5 dispatch paths: text→PDF, text→Word, scanned→PDF, scanned→Word, image→Word; +Markdown export), translate_queue.py, tm_manager.py, glossary_manager.py
- Parse: app/parsers/pdf_parser.py, segment_merger.py (7 rules), image_parser.py (classify), docx_parser.py, xlsx_parser.py
- Export: app/exporters/pdf2zh_exporter.py (PDF via pdf2zh subprocess), pdf_to_docx_exporter.py (Word 3 modes), docx_inplace_exporter.py (Word 原地翻译, 100% 格式保留), markdown_exporter.py (PDF/Word→MD via PyMuPDF4LLM/Docling/Marker/pandoc), scanned_pdf_processor.py (OCRmyPDF preprocessing), docx_exporter.py, xlsx_exporter.py
- Engines: app/engines/base.py, deepseek.py, deepl.py, qwen.py, glm.py, minimax.py, ollama.py, llama_cpp.py
- OCR: app/ocr/base.py, paddle_ocr.py, text_normalizer.py
- Image: app/image/text_overlay.py
- DB: app/db/database.py (7 tables, WAL mode), models.py
- Crypto: app/core/encryption.py (Fernet singleton)

## Data dir
%APPDATA%/DocTranslator/ → data.db, config.json, models/llm/, models/ocr/

## pdf2zh 虚拟环境
`.venv_pdf2zh/` — Python 3.12, pdf2zh 1.9.11, OCRmyPDF 17.4.2, CLI at `.venv_pdf2zh/Scripts/pdf2zh.exe`

## 外部依赖
- **Ghostscript 10.04.0**: `C:\Program Files\gs\gs10.04.0\bin\gswin64c.exe` (OCRmyPDF 必需)
  - ScannedPdfProcessor 会自动检测并加入 PATH

## 设计决策
- **PDF 格式**: 使用 pdf2zh 原始输出，不做样式后处理。粗体/颜色丢失是 pdf2zh 的已知限制，后处理会破坏排版质量。
- **PDF→Word 路径**: 采用 pdf2docx/Docling 转 DOCX → docx_inplace 原地翻译，两段拼合可达到高格式保留。
- **扫描件处理**: OCRmyPDF (Tesseract) 预处理统一添加隐藏文字层，后续流程与文字版 PDF 一致。
- **Markdown 双语格式**: 原文用 `>` 引用块标注，译文正文，在 Obsidian/Typora 中渲染效果清晰。
- **删除的旧方案**: `pdf_mirror_exporter.py` (自定义 PDF 翻译管线) 及其测试/诊断脚本已移除。

## Agent System

For complex multi-step work, dispatch to specialized agents via the Agent tool:

| Agent | Name | When to use |
|-------|------|-------------|
| Orchestrator | `doc-translator-orchestrator` | Multi-step features, quality improvement loops, bug fixes requiring coordination |
| Coder | `doc-translator-coder` | Implementation work — parsers, exporters, engines, GUI |
| Tester | `doc-translator-tester` | Running tests, debugging failures, root cause analysis |
| Evaluator | `doc-translator-evaluator` | Independent quality assessment of translation output |

Agent definitions: `~/.claude/agents/doc-translator-*.md`

### When to use agents
- Simple single-file fixes → do directly, no agent needed
- Multi-file features, quality issues, or anything needing verification → use Orchestrator
- The Orchestrator manages the coder→tester→evaluator feedback loop

## Next: Phase 5
测试覆盖和 CI、审校编辑器增强、术语表高级功能
