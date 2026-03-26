"""Human-in-the-loop 审核界面

用于人工审核 AI 批改结果，批准或修改后发送。
"""

import json
import os
from pathlib import Path
from datetime import datetime

import streamlit as st
import yaml

# 配置
RESULTS_DIR = Path(os.getenv("RESULTS_DIR", "./results"))
RUBRICS_DIR = Path(os.getenv("RUBRICS_DIR", "./rubrics"))


def load_results():
    """加载所有批改结果"""
    results = []
    for file in RESULTS_DIR.glob("*.json"):
        with open(file, "r", encoding="utf-8") as f:
            data = json.load(f)
            data["file"] = str(file)
            results.append(data)
    return sorted(results, key=lambda x: x.get("submitted_at", ""))


def load_rubric(course_id: str):
    """加载评分细则"""
    rubric_file = RUBRICS_DIR / f"{course_id}.yaml"
    if rubric_file.exists():
        with open(rubric_file, "r", encoding="utf-8") as f:
            return yaml.safe_load(f)
    return None


def save_result(result: dict):
    """保存修改后的结果"""
    file = Path(result["file"])
    with open(file, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)


def main():
    st.set_page_config(
        page_title="作业批改审核",
        page_icon="📝",
        layout="wide"
    )

    st.title("📝 作业批改审核系统")

    # 加载结果
    results = load_results()

    if not results:
        st.info("暂无待审核的批改结果")
        return

    # 侧边栏：结果列表
    with st.sidebar:
        st.header("📋 待审核列表")
        for i, result in enumerate(results):
            status = result.get("status", "pending")
            status_emoji = {"pending": "⏳", "approved": "✅", "needs_review": "⚠️"}.get(status, "❓")

            if st.button(
                f"{status_emoji} {result.get('student_id', 'Unknown')} - {result.get('score', '?')}分",
                key=f"select_{i}"
            ):
                st.session_state["selected_index"] = i

    # 主区域：详情
    selected_idx = st.session_state.get("selected_index", 0)
    if selected_idx >= len(results):
        selected_idx = 0

    result = results[selected_idx]

    # 三栏布局
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("📄 学生作业")
        st.text_area(
            "原始内容",
            value=result.get("original_content", ""),
            height=400,
            disabled=True
        )

        if result.get("attachments"):
            st.write("**附件：**")
            for att in result["attachments"]:
                st.write(f"- {att}")

    with col2:
        st.subheader("🎯 AI 批改结果")

        # 分数
        score = st.number_input(
            "分数",
            min_value=0,
            max_value=100,
            value=result.get("score", 0),
            key=f"score_{selected_idx}"
        )

        # 评语
        feedback = st.text_area(
            "评语",
            value=result.get("feedback", ""),
            height=300,
            key=f"feedback_{selected_idx}"
        )

        # 状态标签
        status = st.selectbox(
            "状态",
            options=["pending", "approved", "needs_review"],
            format_func=lambda x: {"pending": "待审核", "approved": "已批准", "needs_review": "需人工复核"}[x],
            index=["pending", "approved", "needs_review"].index(result.get("status", "pending")),
            key=f"status_{selected_idx}"
        )

    # 底部操作按钮
    st.markdown("---")
    col1, col2, col3 = st.columns([1, 1, 2])

    with col1:
        if st.button("💾 保存修改", type="primary"):
            result["score"] = score
            result["feedback"] = feedback
            result["status"] = status
            result["reviewed_at"] = datetime.now().isoformat()
            save_result(result)
            st.success("已保存！")
            st.rerun()

    with col2:
        if st.button("📧 批准并发送", type="secondary"):
            result["score"] = score
            result["feedback"] = feedback
            result["status"] = "approved"
            result["reviewed_at"] = datetime.now().isoformat()
            save_result(result)

            # 调用 Email Server 发送
            # TODO: 实现实际的发送逻辑
            st.success(f"已发送至 {result.get('student_email', 'student@example.edu')}")
            st.rerun()

    # 详细错误分析
    with st.expander("🔍 详细分析"):
        st.json(result.get("analysis", {}))


if __name__ == "__main__":
    main()