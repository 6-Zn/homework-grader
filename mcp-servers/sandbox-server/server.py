"""Sandbox MCP Server - 评测节点

在隔离的 Docker 容器中执行代码，返回运行结果。
"""

import os
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Optional
from datetime import datetime

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from dotenv import load_dotenv
import docker

load_dotenv()

# 初始化 MCP Server
server = Server("sandbox-server")

# 配置
SANDBOX_TIMEOUT = int(os.getenv("SANDBOX_TIMEOUT", 30))
SANDBOX_MEMORY_LIMIT = os.getenv("SANDBOX_MEMORY_LIMIT", "256m")

# Docker 客户端
docker_client = docker.from_env()

# 语言配置
LANGUAGE_CONFIG = {
    "python": {
        "image": "python:3.11-slim",
        "extension": ".py",
        "run_cmd": "python {file}",
    },
    "cpp": {
        "image": "gcc:13",
        "extension": ".cpp",
        "compile_cmd": "g++ -o {output} {file}",
        "run_cmd": "{output}",
    },
    "c": {
        "image": "gcc:13",
        "extension": ".c",
        "compile_cmd": "gcc -o {output} {file}",
        "run_cmd": "{output}",
    },
    "java": {
        "image": "openjdk:21-slim",
        "extension": ".java",
        "compile_cmd": "javac {file}",
        "run_cmd": "java {classname}",
    },
}


def run_in_docker(code: str, language: str, test_cases: list[dict]) -> dict:
    """在 Docker 容器中执行代码"""
    if language not in LANGUAGE_CONFIG:
        return {"error": f"不支持的语言: {language}"}

    config = LANGUAGE_CONFIG[language]
    results = []

    try:
        # 创建临时目录
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)

            # 写入代码文件
            code_file = tmpdir_path / f"main{config['extension']}"
            code_file.write_text(code, encoding="utf-8")

            # 构建 Docker 命令
            volume_mount = f"{tmpdir_path}:/workspace"
            image = config["image"]

            # 拉取镜像（如果不存在）
            try:
                docker_client.images.get(image)
            except docker.errors.ImageNotFound:
                print(f"正在拉取镜像: {image}")
                docker_client.images.pull(image)

            # 编译（如果需要）
            if "compile_cmd" in config:
                compile_cmd = config["compile_cmd"].format(
                    file=f"/workspace/main{config['extension']}",
                    output="/workspace/main"
                )
                container = docker_client.containers.run(
                    image,
                    f"sh -c '{compile_cmd}'",
                    volumes={tmpdir_path: {"bind": "/workspace", "mode": "rw"}},
                    mem_limit=SANDBOX_MEMORY_LIMIT,
                    timeout=SANDBOX_TIMEOUT,
                    remove=True,
                )

            # 运行测试用例
            for i, test_case in enumerate(test_cases):
                stdin_input = test_case.get("input", "")
                expected_output = test_case.get("expected_output", "")

                run_cmd = config["run_cmd"].format(
                    file=f"/workspace/main{config['extension']}",
                    output="/workspace/main",
                    classname="Main"
                )

                try:
                    container = docker_client.containers.run(
                        image,
                        f"sh -c 'echo \"{stdin_input}\" | {run_cmd}'",
                        volumes={tmpdir_path: {"bind": "/workspace", "mode": "ro"}},
                        mem_limit=SANDBOX_MEMORY_LIMIT,
                        timeout=SANDBOX_TIMEOUT,
                        remove=True,
                        stdout=True,
                        stderr=True,
                    )
                    stdout = container.decode("utf-8")
                    stderr = ""
                    passed = stdout.strip() == expected_output.strip()

                except docker.errors.ContainerError as e:
                    stdout = ""
                    stderr = e.stderr.decode("utf-8") if e.stderr else str(e)
                    passed = False

                except docker.errors.TimeoutError:
                    stdout = ""
                    stderr = "执行超时"
                    passed = False

                except Exception as e:
                    stdout = ""
                    stderr = str(e)
                    passed = False

                results.append({
                    "test_case": i + 1,
                    "input": stdin_input,
                    "expected_output": expected_output,
                    "actual_output": stdout,
                    "stderr": stderr,
                    "passed": passed,
                })

            return {
                "language": language,
                "results": results,
                "summary": {
                    "total": len(test_cases),
                    "passed": sum(1 for r in results if r["passed"]),
                    "failed": sum(1 for r in results if not r["passed"]),
                }
            }

    except Exception as e:
        return {"error": str(e), "results": []}


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="execute_code",
            description="在隔离的 Docker 容器中编译并执行代码，返回 stdout、stderr 和测试结果",
            inputSchema={
                "type": "object",
                "properties": {
                    "language": {
                        "type": "string",
                        "enum": ["python", "cpp", "c", "java"],
                        "description": "编程语言"
                    },
                    "code": {
                        "type": "string",
                        "description": "源代码"
                    },
                    "test_cases": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "input": {"type": "string"},
                                "expected_output": {"type": "string"}
                            }
                        },
                        "description": "测试用例列表"
                    }
                },
                "required": ["language", "code", "test_cases"]
            }
        )
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "execute_code":
        return await execute_code_tool(arguments)
    else:
        return [TextContent(type="text", text=f"未知工具: {name}")]


async def execute_code_tool(arguments: dict) -> list[TextContent]:
    """执行代码"""
    language = arguments["language"]
    code = arguments["code"]
    test_cases = arguments.get("test_cases", [])

    result = run_in_docker(code, language, test_cases)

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