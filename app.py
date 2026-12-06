"""工作台入口。启动：uv run streamlit run app.py"""

import streamlit as st

st.set_page_config(page_title="Agent 评测与归因工作台", page_icon=":material/fact_check:", layout="wide")

# 左侧导航：窄栏、白底、右侧分割线，与正文区（浅灰底）区分；选中项为浅蓝底 + 蓝字
st.html("""<style>
section[data-testid="stSidebar"] {background:#fff; border-right:1px solid #dee0e3;}
section[data-testid="stSidebar"][aria-expanded="true"] {width:208px !important; min-width:208px !important; max-width:208px !important;}
section[data-testid="stSidebar"] [data-testid="stSidebarHeader"] {padding:16px 16px 0; height:auto;}
section[data-testid="stSidebar"] [data-testid="stSidebarNav"] {padding-top:4px;}
[data-testid="stSidebarNavItems"] {padding:0 8px;}
[data-testid="stSidebarNavLink"] {border-radius:6px; padding:6px 10px; margin:1px 0;}
[data-testid="stSidebarNavLink"] span {font-size:14px; color:#1f2329;}
[data-testid="stSidebarNavLink"]:hover {background:#f2f3f5;}
[data-testid="stSidebarNavLink"][aria-current="page"] {background:#e1eaff;}
[data-testid="stSidebarNavLink"][aria-current="page"] span {color:#3370ff; font-weight:600;}
header[data-testid="stHeader"] {background:transparent;}
/* 侧边栏收起时，左上角会出现图标和展开按钮，顶栏内容下移避免重叠 */
.stApp:has(section[data-testid="stSidebar"][aria-expanded="false"]) .page-head {padding-top:60px !important;}
[data-testid="stSidebarLogo"] {height:28px; max-width:180px;}
</style>""")
# 侧边栏展开时显示完整标识；收起后左上角只保留图标
st.logo("assets/logo.svg", size="large", icon_image="assets/logo_icon.svg")

pages = [
    st.Page("views/home.py", title="首页", icon=":material/home:", default=True),
    st.Page("views/cases.py", title="场景与用例", icon=":material/description:"),
    st.Page("views/run.py", title="离线回归测试", icon=":material/play_circle:"),
    st.Page("views/import_logs.py", title="线上日志评测", icon=":material/upload_file:"),
    st.Page("views/results.py", title="结果与归因标注", icon=":material/rule:"),
    st.Page("views/dashboard.py", title="归因看板", icon=":material/bar_chart:"),
    st.Page("views/compare.py", title="版本对比", icon=":material/compare_arrows:"),
    st.Page("views/stability.py", title="稳定性分析", icon=":material/stacked_line_chart:"),
]
st.navigation(pages).run()
