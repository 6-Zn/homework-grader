"""Parser MCP Server - 解析节点

负责解析各类文档格式，支持代码工程和多模态文档（PDF、图片）。
"""

import os
import json
import base64
from pathlib import Path
from typing import Optional

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent, ImageContent

from dotenv import load_dotenv
import anthropic

load_dotenv()

# 初始化 MCP Server
server = Server("parser-server")

# 配置
VISION_API_KEY = os.getenv("VISION_API_KEY", "")
VISION_API_BASE_URL = os.getenv("VISION_API_BASE_URL", "https://api.anthropic.com")

# 初始化 Anthropic 客户端
client = anthropic.Anthropic(api_key=VISION_API_KEY)


def get_file_tree(directory: Path, max_depth: int = 3) -> dict:
    """获取目录树结构"""
    result = {"name": directory.name, "type": "directory", "children": []}

    if max_depth <= 0:
        return result

    try:
        for item in sorted(directory.iterdir()):
            if item.name.startswith("."):
                continue
            if item.is_file():
                result["children"].append({
                    "name": item.name,
                    "type": "file",
                    "size": item.stat().st_size
                })
            elif item.is_dir():
                result["children"].append(
                    get_file_tree(item, max_depth - 1)
                )
    except PermissionError:
        pass

    return result


def read_file_content(filepath: Path) -> Optional[str]:
    """读取文件内容"""
    try:
        # 尝试作为文本读取
        with open(filepath, "r", encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError:
        return None  # 二进制文件


def extract_pdf_text(pdf_path: Path) -> str:
    """提取 PDF 文本内容"""
    try:
        import pypdf
        reader = pypdf.PdfReader(str(pdf_path))
        text_parts = []
        for page in reader.pages:
            text_parts.append(page.extract_text() or "")
        return "\n\n".join(text_parts)
    except ImportError:
        return "[pypdf 未安装，无法解析 PDF]"
    except Exception as e:
        return f"[PDF 解析错误: {str(e)}]"


def pdf_to_images(pdf_path: Path) -> list[str]:
    """将 PDF 页面转换为 base64 图片（用于视觉模型）"""
    try:
        from pdf2image import convert_from_path

        images = convert_from_path(str(pdf_path), dpi=200)
        base64_images = []

        for img in images:
            import io
            buffer = io.BytesIO()
            img.save(buffer, format="PNG")
            base64_images.append(
                base64.b64encode(buffer.getvalue()).decode("utf-8")
            )

        return base64_images

    except ImportError:
        return []
    except Exception as e:
        print(f"PDF 转图片错误: {e}")
        return []


def analyze_image_with_vision(image_base64: str, prompt: str) -> str:
    """使用视觉模型分析图片"""
    try:
        message = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=4096,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": image_base64,
                            },
                        },
                        {
                            "type": "text",
                            "text": prompt
                        }
                    ],
                }
            ],
        )
        return message.content[0].text
    except Exception as e:
        return f"[视觉分析错误: {str(e)}]"


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="read_code_repo",
            description="读取代码工程的目录结构和源码内容",
            inputSchema={
                "type": "object",
                "properties": {
                    "directory_path": {
                        "type": "string",
                        "description": "代码工程目录路径"
                    },
                    "include_content": {
                        "type": "boolean",
                        "description": "是否包含文件内容",
                        "default": True
                    },
                    "max_depth": {
                        "type": "integer",
                        "description": "目录遍历最大深度",
                        "default": 3
                    }
                },
                "required": ["directory_path"]
            }
        ),
        Tool(
            name="extract_multimodal_content",
            description="解析多模态文档（PDF、图片），提取文字并可选用视觉模型理解图表",
            inputSchema={
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "文档文件路径"
                    },
                    "use_vision": {
                        "type": "boolean",
                        "description": "是否使用视觉模型分析图表",
                        "default": False
                    },
                    "vision_prompt": {
                        "type": "string",
                        "description": "视觉分析的提示词",
                        "default": "请详细描述这张图片的内容，特别注意数学公式、图表、网络拓扑等复杂元素。"
                    }
                },
                "required": ["file_path"]
            }
        )
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "read_code_repo":
        return await read_code_repo_tool(arguments)
    elif name == "extract_multimodal_content":
        return await extract_multimodal_tool(arguments)
    else:
        return [TextContent(type="text", text=f"未知工具: {name}")]


async def read_code_repo_tool(arguments: dict) -> list[TextContent]:
    """读取代码工程"""
    directory_path = Path(arguments["directory_path"])
    include_content = arguments.get("include_content", True)
    max_depth = arguments.get("max_depth", 3)

    if not directory_path.exists():
        return [TextContent(type="text", text=f"目录不存在: {directory_path}")]

    result = {
        "directory": str(directory_path),
        "tree": get_file_tree(directory_path, max_depth),
        "files": []
    }

    if include_content:
        # 收集源码文件
        code_extensions = {".py", ".cpp", ".c", ".h", ".java", ".js", ".ts", ".go", ".rs"}
        for filepath in directory_path.rglob("*"):
            if filepath.suffix in code_extensions:
                content = read_file_content(filepath)
                if content:
                    result["files"].append({
                        "path": str(filepath.relative_to(directory_path)),
                        "content": content
                    })

    return [TextContent(
        type="text",
        text=json.dumps(result, ensure_ascii=False, indent=2)
    )]


async def extract_multimodal_tool(arguments: dict) -> list[TextContent]:
    """解析多模态文档"""
    file_path = Path(arguments["file_path"])
    use_vision = arguments.get("use_vision", False)
    vision_prompt = arguments.get(
        "vision_prompt",
        "请详细描述这张图片的内容，特别注意数学公式、图表、网络拓扑等复杂元素。"
    )

    if not file_path.exists():
        return [TextContent(type="text", text=f"文件不存在: {file_path}")]

    result = {
        "file": str(file_path),
        "type": file_path.suffix.lower(),
        "text_content": "",
        "vision_analysis": []
    }

    suffix = file_path.suffix.lower()

    if suffix == ".pdf":
        # 提取 PDF 文本
        result["text_content"] = extract_pdf_text(file_path)

        if use_vision:
            # 转换为图片并用视觉模型分析
            images = pdf_to_images(file_path)
            for i, img_base64 in enumerate(images[:5]):  # 最多分析前5页
                analysis = analyze_image_with_vision(img_base64, vision_prompt)
                result["vision_analysis"].append({
                    "page": i + 1,
                    "analysis": analysis
                })

    elif suffix in {".png", ".jpg", ".jpeg", ".gif", ".bmp"}:
        # 直接处理图片
        with open(file_path, "rb") as f:
            img_base64 = base64.b64encode(f.read()).decode("utf-8")

        if use_vision:
            analysis = analyze_image_with_vision(img_base64, vision_prompt)
            result["vision_analysis"].append({"analysis": analysis})
        else:
            result["text_content"] = "[图片文件，请启用 use_vision 进行分析]"

    elif suffix in {".txt", ".md", ".py", ".cpp", ".c", ".h", ".java"}:
        result["text_content"] = read_file_content(file_path) or "[无法读取文件内容]"

    else:
        result["text_content"] = f"[不支持的文件类型: {suffix}]"

    return [TextContent(
        type="text",
        text=json.dumps(result, ensure_ascii=False, indent=2)
    )]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())