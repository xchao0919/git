# 文本处理工具

本地 Python 脚本：从你有权处理的文件提取文本，识别中文章节、英文 Chapter 或 Markdown 标题，并输出 Markdown 或 TXT。无须服务器或 API 密钥。

## 支持格式与依赖

| 输入 | 所需工具 |
| --- | --- |
| TXT、EPUB | Python 3（标准库） |
| MOBI、AZW3 | 另需 Calibre，`ebook-convert` 可从 PATH 调用 |
| JPG、JPEG | 另需 Tesseract OCR 及简体中文、英文语言包 |

## 快速开始

进入本目录，先用 `python text_tool.py --help` 查看选项。

```sh
python text_tool.py "input.txt" -f md -o "output.md"
python text_tool.py "input.epub" -f txt -o "output.txt"
python text_tool.py "input.txt" --no-empty-line --chunk-size 1200 -o "output.md"
```

- `-f md` / `-f txt`：输出格式，默认 Markdown。
- `-o`：显式指定输出文件，建议使用新的文件名。
- `--chunk-size`：兜底固定字数，默认 1000。
- `--no-empty-line`：禁用空行分割。

Windows 也可以将文件拖入 [拖入此处转换.bat](拖入此处转换.bat)，选择输出格式。

**避免覆盖原文件：** 当前脚本默认使用原文件名改变后缀，没有自动覆盖确认；将 TXT 转 TXT 时尤其可能覆盖原文件。建议显式指定不同的输出路径并先备份。拖拽脚本也使用同名输出，请在副本上使用。

## 注意

EPUB 提取、OCR、章节识别和格式转换均需要人工复核；不保证原排版或识别准确性。仅处理拥有合法权限的材料，不公开受版权保护的文本或个人资料，不绕过数字版权保护。
