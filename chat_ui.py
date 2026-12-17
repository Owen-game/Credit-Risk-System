"""
chat_ui.py
----------
The conversation screen shared by the user panel (Messages) and the admin
panel (User management -> Message user). The history refreshes by itself every
few seconds, so both sides see new messages without clicking anything.
"""

import base64
import html

import streamlit as st

import ui_styles

import messages

REFRESH_SECONDS = 3

CHAT_CSS = """
<style>
.chat-row { display: flex; margin: 0.4rem 0; }
.chat-row.mine { justify-content: flex-end; }
.chat-bubble {
    max-width: 72%;
    padding: 0.55rem 0.85rem;
    border-radius: 12px;
    font-size: 0.95rem;
    line-height: 1.4;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}
.chat-bubble.mine { background: #04572d; color: #ffffff !important; border-radius: 14px 14px 4px 14px; }
.chat-bubble.theirs {
    background: #ffffff;
    color: #11201a !important;
    border: 1px solid #e7e4e4;
    border-radius: 14px 14px 14px 4px;
}
.chat-img { display: block; max-width: 100%; max-height: 320px; border-radius: 8px; margin-bottom: 0.35rem; }
.chat-time { font-size: 0.7rem; margin-top: 0.25rem; opacity: 0.65; }
.chat-empty { color: #66726b !important; padding: 1rem 0; }
html body [data-testid="stChatInput"] {
    border: 1.5px solid #8f9c95 !important;
    border-radius: 14px !important;
    background: #ffffff !important;
    box-shadow: none !important;
}
html body [data-testid="stChatInput"] {
    margin: 3px !important;
    overflow: hidden !important;
}
html body [data-testid="stChatInput"] > div,
html body [data-testid="stChatInput"] [data-baseweb="textarea"],
html body [data-testid="stChatInput"] [data-baseweb="base-input"],
html body [data-testid="stChatInput"] textarea {
    background: transparent !important;
    border: none !important;
    border-radius: 0 !important;
    box-shadow: none !important;
}
html body [data-testid="stBottom"],
html body [data-testid="stBottom"] > div,
html body [data-testid="stBottomBlockContainer"] {
    overflow: visible !important;
}
html body [data-testid="stChatInput"]:focus-within {
    border-color: #067a41 !important;
    box-shadow: 0 0 0 3px rgba(17, 112, 63, 0.14) !important;
}
</style>
"""


@st.cache_data(show_spinner=False, max_entries=200)
def _image_uri(path: str) -> str:
    data = messages.chat_image_bytes(path)
    if data is None:
        return ""
    return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")


def _bubble(msg: dict, viewer: str) -> str:
    mine = msg["sender"] == viewer
    when = msg["created_at"].strftime("%b %d, %H:%M") if msg.get("created_at") else ""
    side = "mine" if mine else "theirs"
    picture = ""
    if msg.get("image_path"):
        uri = _image_uri(msg["image_path"])
        picture = (
            f'<img class="chat-img" src="{uri}" alt="picture">'
            if uri
            else "<i>(picture no longer available)</i>"
        )
    text = html.escape(msg["body"]) if msg.get("body") else ""
    return (
        f'<div class="chat-row {side}"><div class="chat-bubble {side}">'
        f'{picture}{text}'
        f'<div class="chat-time">{html.escape(when)}</div></div></div>'
    )


@st.fragment(run_every=REFRESH_SECONDS)
def thread_view(user_id: int, viewer: str, other_name: str, request_id=None):
    """Message history. `viewer` is 'user' or 'admin'."""
    messages.mark_read(user_id, viewer, request_id)
    thread = messages.get_thread(user_id, request_id=request_id)
    if not thread:
        st.markdown(
            f'<div class="chat-empty">No messages yet. Write to {html.escape(other_name)} below.</div>',
            unsafe_allow_html=True,
        )
        return
    st.markdown("".join(_bubble(m, viewer) for m in thread), unsafe_allow_html=True)


DELETE_CSS = """
<style>
div[class*="st-key-chatdel_"] .stButton > button {
    background: #e5251b !important;
    border: 1px solid #b42318 !important;
    color: #ffffff !important;
    font-weight: 600 !important;
    width: auto !important;
}
div[class*="st-key-chatdel_"] .stButton > button p,
div[class*="st-key-chatdel_"] .stButton > button span {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
}
div[class*="st-key-chatdel_"] .stButton > button:hover {
    background: #b42318 !important;
    border-color: #b42318 !important;
}
</style>
"""


def delete_control(user_id: int, viewer: str, request_id=None):
    """Red "Delete conversation" button (with a confirmation step). Call it at
    the top-left, above the "Messages" heading."""
    st.markdown(DELETE_CSS, unsafe_allow_html=True)
    tag = f"{viewer}_{user_id}_{request_id or 0}"
    confirm_key = f"confirm_delete_chat_{tag}"

    flash = st.session_state.pop("chat_flash", None)
    if flash:
        ui_styles.t_info(flash)

    if st.session_state.get(confirm_key):
        st.warning(
            "Delete this whole conversation? The messages and pictures are removed "
            "for both sides. This cannot be undone."
        )
        yes_col, no_col, _ = st.columns([1.3, 1, 3])
        with yes_col, st.container(key=f"chatdel_yes_{tag}"):
            yes = st.button("Yes, delete", key=f"chat_del_yes_{tag}")
        no = no_col.button("Cancel", key=f"chat_del_no_{tag}")
        if yes:
            st.session_state.pop(confirm_key, None)
            ok = messages.delete_thread(user_id, request_id)
            st.session_state["chat_flash"] = (
                "Conversation deleted." if ok else "Could not delete the conversation."
            )
            st.rerun()
        if no:
            st.session_state.pop(confirm_key, None)
            st.rerun()
        return

    if not messages.get_thread(user_id, limit=1, request_id=request_id):
        return
    with st.container(key=f"chatdel_ask_{tag}"):
        if st.button("Delete conversation", key=f"chat_del_ask_{tag}", icon=":material/delete:"):
            st.session_state[confirm_key] = True
            st.rerun()


def render_chat(user_id: int, viewer: str, other_name: str, request_id=None, show_delete=True):
    """History + the message box pinned at the bottom of the page. The paperclip
    beside the box attaches a picture (e.g. when the admin asks for one)."""
    st.markdown(CHAT_CSS, unsafe_allow_html=True)
    if show_delete:
        delete_control(user_id, viewer, request_id)
    thread_view(user_id, viewer, other_name, request_id)

    value = st.chat_input(
        f"Message {other_name}",
        key=f"chat_input_{viewer}_{user_id}_{request_id or 0}",
        max_chars=messages.MAX_LENGTH,
        accept_file=True,
        file_type=messages.IMAGE_TYPES,
    )
    if value:
        text = value["text"] if "text" in value else ""
        files = value["files"] if "files" in value else []
        image_path = None
        if files:
            ok, result = messages.save_chat_image(files[0])
            if not ok:
                ui_styles.t_error(result)
                return
            image_path = result
        ok, error = messages.send_message(user_id, viewer, text, image_path, request_id)
        if ok:
            st.rerun()
        else:
            ui_styles.t_error(error)
