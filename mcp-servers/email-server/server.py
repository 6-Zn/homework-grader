"""Email MCP Server - 通讯节点

负责收发作业邮件，支持 IMAP 获取和 SMTP 发送。
"""

import os
import json
from datetime import datetime
from email.header import decode_header
from email.utils import parseaddr
from pathlib import Path
from typing import Optional

import imaplib
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from dotenv import load_dotenv

load_dotenv()

# 初始化 MCP Server
server = Server("email-server")

# 配置
IMAP_HOST = os.getenv("ZIMBRA_IMAP_HOST", "imap.example.edu")
IMAP_PORT = int(os.getenv("ZIMBRA_IMAP_PORT", 993))
SMTP_HOST = os.getenv("ZIMBRA_SMTP_HOST", "smtp.example.edu")
SMTP_PORT = int(os.getenv("ZIMBRA_SMTP_PORT", 587))
EMAIL_USER = os.getenv("ZIMBRA_EMAIL", "")
EMAIL_PASS = os.getenv("ZIMBRA_PASSWORD", "")
SUBMISSION_DIR = Path(os.getenv("SUBMISSION_DIR", "./submissions"))


def decode_str(s: str) -> str:
    """解码邮件头字符串"""
    if s is None:
        return ""
    decoded_parts = decode_header(s)
    result = []
    for part, encoding in decoded_parts:
        if isinstance(part, bytes):
            result.append(part.decode(encoding or "utf-8", errors="ignore"))
        else:
            result.append(part)
    return "".join(result)


def extract_student_id(email: str) -> Optional[str]:
    """从邮箱地址提取学号"""
    # 假设学号格式如: 20230001@student.edu
    local_part = email.split("@")[0]
    if local_part.isdigit():
        return local_part
    return None


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="fetch_new_submissions",
            description="拉取邮箱中未读的作业邮件，解析附件并保存到本地工作区。返回结构化的元数据（学号、提交时间、文件路径）。",
            inputSchema={
                "type": "object",
                "properties": {
                    "course_id": {
                        "type": "string",
                        "description": "课程标识，用于筛选邮件主题"
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多拉取的邮件数量",
                        "default": 10
                    }
                },
                "required": ["course_id"]
            }
        ),
        Tool(
            name="send_feedback",
            description="发送批改结果邮件给学生",
            inputSchema={
                "type": "object",
                "properties": {
                    "student_email": {
                        "type": "string",
                        "description": "学生邮箱地址"
                    },
                    "subject": {
                        "type": "string",
                        "description": "邮件主题"
                    },
                    "markdown_body": {
                        "type": "string",
                        "description": "邮件正文（Markdown 格式）"
                    }
                },
                "required": ["student_email", "subject", "markdown_body"]
            }
        )
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "fetch_new_submissions":
        return await fetch_submissions(arguments)
    elif name == "send_feedback":
        return await send_feedback_tool(arguments)
    else:
        return [TextContent(type="text", text=f"未知工具: {name}")]


async def fetch_submissions(arguments: dict) -> list[TextContent]:
    """拉取未读作业邮件"""
    course_id = arguments["course_id"]
    limit = arguments.get("limit", 10)

    results = []

    try:
        # 连接 IMAP
        mail = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
        mail.login(EMAIL_USER, EMAIL_PASS)
        mail.select("INBOX")

        # 搜索未读邮件
        status, messages = mail.search(None, "UNSEEN")
        email_ids = messages[0].split()

        for email_id in email_ids[:limit]:
            status, msg_data = mail.fetch(email_id, "(RFC822)")
            if status != "OK":
                continue

            import email
            msg = email.message_from_bytes(msg_data[0][1])

            # 解析邮件
            subject = decode_str(msg["Subject"])
            sender_email = parseaddr(msg["From"])[1]
            student_id = extract_student_id(sender_email)
            date_str = msg["Date"]

            # 创建学生目录
            student_dir = SUBMISSION_DIR / (student_id or sender_email.split("@")[0])
            student_dir.mkdir(parents=True, exist_ok=True)

            attachments = []

            # 提取附件
            for part in msg.walk():
                if part.get_content_maintype() == "multipart":
                    continue
                if part.get("Content-Disposition") is None:
                    continue

                filename = decode_str(part.get_filename())
                if filename:
                    filepath = student_dir / filename
                    with open(filepath, "wb") as f:
                        f.write(part.get_payload(decode=True))
                    attachments.append(str(filepath))

            results.append({
                "student_id": student_id,
                "student_email": sender_email,
                "subject": subject,
                "submitted_at": date_str,
                "attachments": attachments
            })

        mail.close()
        mail.logout()

        return [TextContent(
            type="text",
            text=json.dumps(results, ensure_ascii=False, indent=2)
        )]

    except Exception as e:
        return [TextContent(type="text", text=f"拉取邮件失败: {str(e)}")]


async def send_feedback_tool(arguments: dict) -> list[TextContent]:
    """发送反馈邮件"""
    student_email = arguments["student_email"]
    subject = arguments["subject"]
    markdown_body = arguments["markdown_body"]

    try:
        msg = MIMEMultipart("alternative")
        msg["From"] = EMAIL_USER
        msg["To"] = student_email
        msg["Subject"] = subject

        # 简单的 Markdown 转 HTML（可后续增强）
        import markdown
        html_body = markdown.markdown(markdown_body)

        msg.attach(MIMEText(markdown_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        # 发送
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
            smtp.starttls()
            smtp.login(EMAIL_USER, EMAIL_PASS)
            smtp.send_message(msg)

        return [TextContent(type="text", text=f"邮件已发送至 {student_email}")]

    except Exception as e:
        return [TextContent(type="text", text=f"发送邮件失败: {str(e)}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream)


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())