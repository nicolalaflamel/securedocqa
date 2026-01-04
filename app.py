import streamlit as st
import requests
from urllib.parse import urljoin

# FastAPI バックエンドのURL
API_BASE_URL = "http://localhost:8000"

st.set_page_config(page_title="セキュアドキュメントQA", layout="centered")

# セッション状態の初期化
if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "user_email" not in st.session_state:
    st.session_state.user_email = None
if "page" not in st.session_state:
    st.session_state.page = "login"


def login(email: str, password: str):
    """ログイン処理"""
    try:
        response = requests.post(
            urljoin(API_BASE_URL, "/auth/login"),
            json={"email": email, "password": password},
            timeout=10,
        )
        if response.status_code == 200:
            data = response.json()
            st.session_state.access_token = data["access_token"]
            st.session_state.user_email = email
            st.session_state.page = "main"
            st.success("ログインしました！")
            st.rerun()
        elif response.status_code == 401:
            st.error("メールアドレスまたはパスワードが正しくありません")
        else:
            st.error(f"ログインに失敗しました: {response.status_code}")
    except requests.exceptions.ConnectionError:
        st.error("バックエンドサーバーに接続できません")
    except Exception as e:
        st.error(f"エラーが発生しました: {str(e)}")


def register(email: str, password: str, password_confirm: str):
    """新規登録処理"""
    if password != password_confirm:
        st.error("パスワードが一致しません")
        return

    try:
        response = requests.post(
            urljoin(API_BASE_URL, "/auth/register"),
            json={"email": email, "password": password},
            timeout=10,
        )
        if response.status_code == 200:
            st.success("登録が完了しました！ログイン画面に戻ります")
            st.session_state.page = "login"
            st.rerun()
        elif response.status_code == 409:
            st.error("このメールアドレスは既に登録されています")
        else:
            st.error(f"登録に失敗しました: {response.status_code}")
    except requests.exceptions.ConnectionError:
        st.error("バックエンドサーバーに接続できません")
    except Exception as e:
        st.error(f"エラーが発生しました: {str(e)}")


def show_login_page():
    """ログイン画面の表示"""
    st.title("🔐 セキュアドキュメントQA")
    st.subheader("ログイン")

    with st.form("login_form"):
        email = st.text_input("メールアドレス", placeholder="example@email.com")
        password = st.text_input("パスワード", type="password")
        submit = st.form_submit_button("ログイン")

        if submit:
            if email and password:
                login(email, password)
            else:
                st.error("メールアドレスとパスワードを入力してください")

    col1, col2 = st.columns(2)
    with col2:
        if st.button("新規登録"):
            st.session_state.page = "register"
            st.rerun()


def show_register_page():
    """新規登録画面の表示"""
    st.title("🔐 セキュアドキュメントQA")
    st.subheader("新規登録")

    with st.form("register_form"):
        email = st.text_input("メールアドレス", placeholder="example@email.com")
        password = st.text_input("パスワード", type="password")
        password_confirm = st.text_input("パスワード（確認）", type="password")
        submit = st.form_submit_button("登録")

        if submit:
            if email and password and password_confirm:
                register(email, password, password_confirm)
            else:
                st.error("全ての項目を入力してください")

    col1, col2 = st.columns(2)
    with col1:
        if st.button("ログイン画面に戻る"):
            st.session_state.page = "login"
            st.rerun()


def show_main_page():
    """メイン画面の表示"""
    st.title("🔐 セキュアドキュメントQA")
    st.subheader(f"ようこそ、{st.session_state.user_email}さん")

    col1, col2, col3 = st.columns(3)
    with col3:
        if st.button("ログアウト"):
            st.session_state.access_token = None
            st.session_state.user_email = None
            st.session_state.page = "login"
            st.rerun()

    st.markdown("---")
    st.info("このページは後で実装します")


# ページのルーティング
if st.session_state.access_token:
    show_main_page()
elif st.session_state.page == "register":
    show_register_page()
else:
    show_login_page()
