# DocTranslator Project State (2026-05-04)

## Completed: Phase 1 (MVP) + Phase 2 (OCR) + Phase 3 (Multi-Engine) + Phase 4 (Deepening)

### Bug Fixes (2026-05-03 ~ 2026-05-04)
- **docx_exporter.py**: 修复 export_bilingual_vertical docstring 丢失、total_paragraphs 未统计
- **editor.py**: 修复 _export_docx TranslationMap 类型冲突 dict[str,str] -> dict[int,str]

### Phase 4 深化新增（2026-05-04）
- **glossary GUI 增强** (476行): 批量操作、列头排序、分页、统计、双击编辑
- **Excel 批注翻译** (xlsx_exporter.py): export_to_xlsx 新增 comment_translations 参数
- **图表翻译容错**: 双层 try/except，单张图表失败不影响整体

### PDF 翻译方案
- **pdf2zh (PDFMathTranslate)** 作为 PDF 格式输出的翻译引擎
- 通过 subprocess 调用独立 `.venv_pdf2zh` (Python 3.12) 中的 pdf2zh CLI
- 输出: `{filename}-mono.pdf` (仅译文) 和 `{filename}-dual.pdf` (双语对照)
- 水印去除: `--watermark-output-mode no_watermark`
- 文件压缩: PyMuPDF 字体子集化 + garbage=4 (~19MB -> ~300KB, 98% 压缩)

## Architecture
```
main.py -> PyQt6 GUI -> TaskManager (background thread)
                    -> TranslateQueue (TM first, retry w/ backoff)
                    -> Engine Adapters -> API / local model
                    -> OCR Engine -> Parser -> SegmentMerger -> Exporter
                    
                    +-- Word 输入: docx_inplace -> 原地翻译 runs -> .docx (100% 格式保留)
                    |     +-- .doc 旧格式: Word COM 自动转 .docx 后同流程
                    +-- PDF->Word: parse -> translate -> docx (格式会丢失)
                    +-- PDF->PDF: pdf2zh subprocess -> PDF (mono/dual, 格式保留)
```

## What works (when deps installed)
- Drop PDF, detects text/scanned -> pdf2zh -> PDF (格式保留)
- PDF 格式输出: pdf_mono / pdf_bilingual via pdf2zh-next + RapidOCR
- Word 输入: .docx/.doc 原地翻译 (100% 格式保留), .doc 自动通过 Word COM 转为 .docx
- Pure images: classify -> OCR + text overlay or skip
- API keys encrypted via Fernet in SQLite key_store
- Progress bar, pause/resume/cancel, quick preview, history
- **Phase 3**: All 7 engines implemented + TM + Glossary + Model Manager GUI
- **Phase 4 深化**: Glossary GUI 增强 + Excel 批注翻译

## Engine status
| Engine | Type | File | Status |
|--------|------|------|--------|
| DeepSeek | Cloud API | deepseek.py | Working |
| DeepL | Cloud API | deepl.py | Complete |
| Qwen | Cloud API | qwen.py | Complete |
| GLM | Cloud API | glm.py | Complete |
| MiniMax | Cloud API | minimax.py | Complete |
| Ollama | Local HTTP | ollama.py | Complete |
| llama.cpp | Local GGUF | llama_cpp.py | Complete |

## Engine -> pdf2zh service mapping
| DocTranslator | pdf2zh --service |
|---------------|------------------|
| deepseek | deepseek |
| qwen | qwen-mt |
| glm | zhipu |
| deepl | deepl |
| ollama | ollama |

## Current file status (Phase 4+)
| File | Status | Description |
|------|--------|-------------|
| docx_parser.py | 323行, 功能完整 | 段落/表格/图片解析 |
| xlsx_parser.py | 303行, 功能完整 | Sheet/单元格分类/图表/批注 |
| docx_exporter.py | 395行, 已修复 | 3种导出 + 格式简报 |
| xlsx_exporter.py | 320行, 已增强 | 新增批注翻译 + 图表容错 |
| editor.py | 501行, 已修复 | 审校 GUI + 导出链 |
| glossary.py | 476行, 已增强 | 批量/排序/分页/统计 + CSV |

## Key file map
- Entry: main.py
- GUI: main_window.py, settings.py, history.py, model_manager.py, glossary.py, editor.py
- Core: task_manager.py, translate_queue.py, tm_manager.py, glossary_manager.py
- Parse: pdf_parser.py, segment_merger.py, image_parser.py, docx_parser.py, xlsx_parser.py
- Export: pdf2zh_exporter.py, pdf_to_docx_exporter.py, docx_inplace_exporter.py, docx_exporter.py, xlsx_exporter.py, markdown_exporter.py, scanned_pdf_processor.py
- Engines: base.py, deepseek.py, deepl.py, qwen.py, glm.py, minimax.py, ollama.py, llama_cpp.py
- OCR: base.py, paddle_ocr.py, text_normalizer.py
- Image: text_overlay.py
- DB: database.py (7 tables, WAL mode), models.py
- Crypto: encryption.py (Fernet singleton)
- Tests: test_docx_parser.py, test_glossary.py, test_ocr_adapters.py, test_task_resume.py, test_xlsx_parser.py

## Data dir
%APPDATA%/DocTranslator/ -> data.db, config.json, models/llm/, models/ocr/

## pdf2zh 虚拟环境
`.venv_pdf2zh/` - Python 3.12, pdf2zh 1.9.11, CLI at `.venv_pdf2zh/Scripts/pdf2zh.exe`

## 设计决策
- **PDF 格式**: 使用 pdf2zh 原始输出，不做样式后处理
- **删除的旧方案**: pdf_mirror_exporter.py 及其相关脚本已移除


## Phase 4 深化完成状态（2026-05-04）

| 文件 | 行数 | 状态 | 说明 |
|------|------|------|------|
| docx_parser.py | 331 | ✅ 已增强 | vMerge backfill 算法，支持任意行数列合并 |
| docx_exporter.py | 395 | ✅ 已修复 | docstring + total_paragraphs + 格式简报 |
| editor.py | 498 | ✅ 已修复 | docstring 英文化 + TranslationMap 类型修复 |
| glossary.py | 476 | ✅ 已增强 | 批量/排序/分页/统计/双击编辑 |
| xlsx_exporter.py | 320 | ✅ 已增强 | 批注翻译 + 图表容错 |
| xlsx_parser.py | 303 | ✅ 可用 | cell_ref 格式一致，无需修改 |

## Agent System

| Agent | Name | When to use |
|-------|------|-------------|
| Orchestrator | doc-translator-orchestrator | Multi-step features, quality loops, bug fixes |
| Coder | doc-translator-coder | Implementation work |
| Tester | doc-translator-tester | Running tests, debugging |
| Evaluator | doc-translator-evaluator | Quality assessment |

Agent definitions: ~/.Codex/agents/doc-translator-*.md

## Next: Phase 5
- Review editor (editor.py 已有基础架构，可继续增强)
- Detailed DOCX structure analysis (docx_parser.py 深化)
- Excel translation improvements
- Test coverage and CI
