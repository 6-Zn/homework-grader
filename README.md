# Homework Grader

基于 MCP 的智能作业批改系统。

## 架构

```
┌─────────────────────────────────────────────────────────┐
│                    Claude Agent                          │
│                    (大脑/调度器)                          │
└─────────────┬─────────────┬─────────────┬───────────────┘
              │             │             │
              ▼             ▼             ▼
       ┌──────────┐  ┌──────────┐  ┌──────────┐
       │  Email   │  │  Parser  │  │ Sandbox  │
       │  Server  │  │  Server  │  │  Server  │
       └──────────┘  └──────────┘  └──────────┘
       收发邮件        解析文档        执行代码
```

## MCP Servers

### 1. Email Server (通讯节点)
- `fetch_new_submissions(course_id)`: 拉取未读作业
- `send_feedback(student_email, subject, body)`: 发送批改结果

### 2. Parser Server (解析节点)
- `read_code_repo(directory_path)`: 提取代码工程
- `extract_multimodal_content(file_path)`: 解析 PDF/图片

### 3. Sandbox Server (评测节点)
- `execute_code(language, code, test_cases)`: 沙盒执行代码

## 快速开始

```bash
# 1. 创建虚拟环境
python -m venv venv
source venv/bin/activate

# 2. 安装依赖
pip install -r requirements.txt

# 3. 配置环境变量
cp .env.example .env
# 编辑 .env 填入实际配置

# 4. 启动 MCP servers
python mcp-servers/email-server/server.py
```

## 目录结构

```
homework-grader/
├── mcp-servers/       # MCP 服务器
│   ├── email-server/  # 通讯节点
│   ├── parser-server/ # 解析节点
│   └── sandbox-server/# 评测节点
├── frontend/          # Human-in-the-loop 界面
├── results/           # 批改结果
├── submissions/       # 作业暂存
├── rubrics/           # 评分细则
└── config/            # 配置文件
```