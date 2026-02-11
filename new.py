import streamlit as st
import pdfplumber
from docx import Document
import pandas as pd
import os
import re
from fuzzywuzzy import process, fuzz

# --- 1. 配置与初始化 ---
st.set_page_config(page_title="电网操作票智能审核系统-工业精准版", layout="wide")

TEMPLATE_DIR = "./templates"
if not os.path.exists(TEMPLATE_DIR):
    os.makedirs(TEMPLATE_DIR)

# 核心安全术语及规范
STRICT_PHRASE = "验明三相确无电压"
# ✨ 修复点：扩充关键词库，加入“断开”等
ACTION_KEYWORDS = [
    "分闸", "合闸", "拉开", "合上", "检查", "验电", "验明", "合入",
    "切断", "挂设", "拆除", "装设", "断开", "投入", "退出", "取下", "装上"
]


# --- 2. 核心功能函数 ---

def clean_text_for_compare(text):
    """用于比对的深度清洗"""
    return re.sub(r'[^\u4e00-\u9fa5a-zA-Z0-9]', '', text)


def robust_extract_steps(text):
    """
    ✨ 优化版步骤提取：
    1. 加入更多动词锚点
    2. 放宽长度限制
    3. 优化编号剔除算法
    """
    lines = text.split('\n')
    steps = []
    for line in lines:
        clean_line = line.strip()
        # 只要包含动词且长度合理
        if any(k in clean_line for k in ACTION_KEYWORDS) and len(clean_line) >= 4:
            # 去除行首复杂的编号
            processed_step = re.sub(r'^[\d\s\.\-\(\)①②③④⑤⑥⑦⑧⑨⑩\[\]【】]+', '', clean_line)
            if any(k in processed_step for k in ACTION_KEYWORDS):
                steps.append(processed_step.strip())
    return steps


def extract_all_possible_text(file):
    """全量提取：文本 + 表格"""
    text = ""
    try:
        if file.name.lower().endswith('.docx'):
            doc = Document(file)
            text = "\n".join([para.text for para in doc.paragraphs])
        elif file.name.lower().endswith('.pdf'):
            with pdfplumber.open(file) as pdf:
                for page in pdf.pages:
                    # 提取纯文本
                    text += (page.extract_text() or "") + "\n"
                    # 提取表格并强制转换成行文本
                    tables = page.extract_tables()
                    for table in tables:
                        for row in table:
                            text += " ".join([str(i) for i in row if i]) + "\n"
    except Exception as e:
        st.error(f"提取失败: {e}")
    return text


@st.cache_data
def load_and_parse_templates():
    lib = []
    for filename in os.listdir(TEMPLATE_DIR):
        if filename.lower().endswith(".pdf"):
            path = os.path.join(TEMPLATE_DIR, filename)
            # 使用更暴力的方式解析模板，确保不漏步
            with pdfplumber.open(path) as pdf:
                full_text = ""
                for page in pdf.pages:
                    full_text += (page.extract_text() or "") + "\n"
                    ts = page.extract_tables()
                    for t in ts:
                        for r in t: full_text += " ".join([str(i) for i in r if i]) + "\n"

            steps = robust_extract_steps(full_text)
            # 提取任务名
            match = re.search(r"操作任务[:：]\s*(.*)", full_text)
            task = match.group(1).split('\n')[0].strip() if match else filename
            lib.append({"task": task, "steps": steps, "file": filename})
    return lib


# --- 3. UI 界面 ---

st.title("⚡ 电网操作票智能审核系统")
st.markdown("---")

templates = load_and_parse_templates()

with st.sidebar:
    st.header("📋 模板库管理")
    st.info(f"已加载 {len(templates)} 个模板")
    if st.button("🔄 刷新模板库"):
        st.cache_data.clear()
        st.rerun()
    uploaded_file = st.file_uploader("上传待审核操作票", type=['pdf', 'docx'])

if uploaded_file:
    # 提取内容
    raw_content = extract_all_possible_text(uploaded_file)
    draft_steps = robust_extract_steps(raw_content)

    # 匹配模板
    if templates:
        task_names = [t['task'] for t in templates]
        best_task_name, score = process.extractOne(uploaded_file.name, task_names)
        matched_temp = next(t for t in templates if t['task'] == best_task_name)

        st.success(f"🔍 匹配模板：**{matched_temp['task']}**")

        tab1, tab2 = st.tabs(["🚨 审核结果", "🔬 解析调试 (重点检查此处)"])

        with tab1:
            # 1. 缺失项检查
            missing = []
            for t_s in matched_temp['steps']:
                # 使用清洗后的文本进行模糊比对
                found = any(fuzz.token_set_ratio(clean_text_for_compare(t_s),
                                                 clean_text_for_compare(d_s)) > 85 for d_s in draft_steps)
                if not found:
                    missing.append(t_s)

            if missing:
                st.error("❗ 检测到缺失步骤：")
                for m in missing: st.write(f"❌ {m}")
            else:
                st.success("✅ 步骤对标完全一致！")

            # 2. 强规范性检查（如：验明三相确无电压）
            if "接地" in "".join(draft_steps) and STRICT_PHRASE not in "".join(draft_steps).replace(" ", ""):
                st.error(f"🔴 违章：未包含法定术语 ‘{STRICT_PHRASE}’！")

        with tab2:
            st.warning("如果‘断开’操作没识别出来，请检查下方列表中是否存在该行：")
            col_left, col_right = st.columns(2)
            with col_left:
                st.write("**[标准模板] 提取到的步骤：**")
                st.write(matched_temp['steps'])
            with col_right:
                st.write("**[上传文档] 提取到的步骤：**")
                st.write(draft_steps)
    else:
        st.error("templates 文件夹中没有 PDF 模板！")
